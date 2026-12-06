"""Persistence. In-memory for tests/dev, SQLite (WAL) for single-node production."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import replace
from typing import Any, Protocol

from evalforge.models import Status, SubmissionRecord

_UPDATABLE = {"status", "report", "error", "attempts"}


class SubmissionStore(Protocol):
    async def create(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        """Insert. If `idempotency_key` already exists return (existing, False)."""
        ...

    async def get(self, submission_id: str) -> SubmissionRecord | None: ...

    async def update(self, submission_id: str, **fields: Any) -> SubmissionRecord: ...

    async def list_unfinished(self) -> list[SubmissionRecord]: ...

    async def close(self) -> None: ...


def _check_fields(fields: dict[str, Any]) -> None:
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"cannot update fields: {sorted(unknown)}")


class InMemoryStore:
    def __init__(self, max_finished: int = 10_000) -> None:
        self._records: OrderedDict[str, SubmissionRecord] = OrderedDict()
        self._keys: dict[str, str] = {}
        self._max_finished = max_finished

    async def create(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        key = record.idempotency_key
        if key is not None and key in self._keys:
            return replace(self._records[self._keys[key]]), False
        self._records[record.id] = replace(record)
        if key is not None:
            self._keys[key] = record.id
        self._evict()
        return record, True

    async def get(self, submission_id: str) -> SubmissionRecord | None:
        rec = self._records.get(submission_id)
        return replace(rec) if rec else None

    async def update(self, submission_id: str, **fields: Any) -> SubmissionRecord:
        _check_fields(fields)
        rec = self._records[submission_id]
        for name, value in fields.items():
            setattr(rec, name, value)
        rec.updated_at = time.time()
        return replace(rec)

    async def list_unfinished(self) -> list[SubmissionRecord]:
        return [replace(r) for r in self._records.values() if not r.status.finished]

    async def close(self) -> None:
        return None

    def _evict(self) -> None:
        finished = [i for i, r in self._records.items() if r.status.finished]
        for sid in finished[: max(0, len(finished) - self._max_finished)]:
            rec = self._records.pop(sid)
            if rec.idempotency_key:
                self._keys.pop(rec.idempotency_key, None)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    status TEXT NOT NULL,
    request TEXT NOT NULL,
    report TEXT,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions(status);
"""


class SqliteStore:
    """One connection guarded by a lock; blocking calls are pushed to a thread."""

    def __init__(self, path: str) -> None:
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(_SCHEMA)

    # ---- sync helpers (run in a worker thread) ----
    @staticmethod
    def _row(row: sqlite3.Row) -> SubmissionRecord:
        return SubmissionRecord(
            id=row["id"],
            status=Status(row["status"]),
            request=json.loads(row["request"]),
            report=json.loads(row["report"]) if row["report"] else None,
            error=row["error"],
            attempts=row["attempts"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            idempotency_key=row["idempotency_key"],
        )

    def _create(self, rec: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO submissions (id, idempotency_key, status, request, attempts,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (rec.id, rec.idempotency_key, rec.status.value, json.dumps(rec.request),
                     rec.attempts, rec.created_at, rec.updated_at),
                )  # fmt: skip
                return rec, True
            except sqlite3.IntegrityError:
                if rec.idempotency_key is None:
                    raise
                row = self._db.execute(
                    "SELECT * FROM submissions WHERE idempotency_key = ?", (rec.idempotency_key,)
                ).fetchone()
                return self._row(row), False

    def _get(self, sid: str) -> SubmissionRecord | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM submissions WHERE id = ?", (sid,)).fetchone()
        return self._row(row) if row else None

    def _update(self, sid: str, fields: dict[str, Any]) -> SubmissionRecord:
        cols, params = ["updated_at = ?"], [time.time()]
        for name, value in fields.items():
            cols.append(f"{name} = ?")
            if name == "status":
                params.append(Status(value).value)
            elif name == "report":
                params.append(json.dumps(value) if value is not None else None)
            else:
                params.append(value)
        with self._lock:
            cur = self._db.execute(
                f"UPDATE submissions SET {', '.join(cols)} WHERE id = ?",  # noqa: S608
                (*params, sid),
            )
            if cur.rowcount == 0:
                raise KeyError(sid)
            row = self._db.execute("SELECT * FROM submissions WHERE id = ?", (sid,)).fetchone()
        return self._row(row)

    def _unfinished(self) -> list[SubmissionRecord]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM submissions WHERE status IN (?, ?) ORDER BY created_at",
                (Status.QUEUED.value, Status.RUNNING.value),
            ).fetchall()
        return [self._row(r) for r in rows]

    # ---- async API ----
    async def create(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        return await asyncio.to_thread(self._create, record)

    async def get(self, submission_id: str) -> SubmissionRecord | None:
        return await asyncio.to_thread(self._get, submission_id)

    async def update(self, submission_id: str, **fields: Any) -> SubmissionRecord:
        _check_fields(fields)
        return await asyncio.to_thread(self._update, submission_id, fields)

    async def list_unfinished(self) -> list[SubmissionRecord]:
        return await asyncio.to_thread(self._unfinished)

    async def close(self) -> None:
        with self._lock:
            self._db.close()

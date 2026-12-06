import asyncio
import os
import tempfile

import pytest

from evalforge.models import Status, SubmissionRecord
from evalforge.store import InMemoryStore, SqliteStore


def _exercise(store):
    async def go():
        rec, created = await store.create(SubmissionRecord.new({"code": "x"}, "key-1"))
        assert created and rec.status is Status.QUEUED

        again, created2 = await store.create(SubmissionRecord.new({"code": "y"}, "key-1"))
        assert not created2 and again.id == rec.id          # idempotent

        upd = await store.update(rec.id, status=Status.RUNNING, attempts=1)
        assert upd.status is Status.RUNNING and upd.attempts == 1
        assert [r.id for r in await store.list_unfinished()] == [rec.id]

        await store.update(rec.id, status=Status.DONE, report={"verdict": "accepted"})
        got = await store.get(rec.id)
        assert got.report == {"verdict": "accepted"} and got.status.finished
        assert await store.list_unfinished() == []
        assert await store.get("missing") is None
        with pytest.raises(ValueError):
            await store.update(rec.id, request={})        # immutable field
        await store.close()

    asyncio.run(go())


def test_in_memory_store_contract():
    _exercise(InMemoryStore())


def test_sqlite_store_contract():
    with tempfile.TemporaryDirectory() as d:
        _exercise(SqliteStore(os.path.join(d, "t.db")))


def test_sqlite_survives_restart():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.db")

        async def first():
            s = SqliteStore(path)
            rec, _ = await s.create(SubmissionRecord.new({"code": "x"}))
            await s.close()
            return rec.id

        async def second(sid):
            s = SqliteStore(path)
            got = await s.get(sid)
            await s.close()
            return got

        sid = asyncio.run(first())
        assert asyncio.run(second(sid)).status is Status.QUEUED


def test_in_memory_eviction_only_drops_finished_records():
    async def go():
        s = InMemoryStore(max_finished=1)
        ids = []
        for _ in range(3):
            rec, _ = await s.create(SubmissionRecord.new({}))
            await s.update(rec.id, status=Status.DONE)
            ids.append(rec.id)
        pending, _ = await s.create(SubmissionRecord.new({}))
        assert await s.get(pending.id) is not None
        assert await s.get(ids[0]) is None

    asyncio.run(go())

"""Bounded async job queue with workers, retries, idempotency and graceful shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from dataclasses import dataclass

from evalforge.analysis import Policy
from evalforge.grader import grade
from evalforge.metrics import Metrics
from evalforge.models import Status, SubmissionRecord, SubmissionRequest
from evalforge.sandbox.base import Sandbox, SandboxError
from evalforge.store import SubmissionStore

log = logging.getLogger("evalforge.scheduler")


class QueueFull(Exception):
    """Backpressure signal: the API maps this to HTTP 429."""


class ServiceClosed(Exception):
    """The service is shutting down and accepts no new work."""


@dataclass(frozen=True, slots=True)
class ServiceConfig:
    workers: int = 4
    queue_size: int = 256
    max_attempts: int = 3
    job_timeout: float = 120.0
    backoff_base: float = 0.5
    backoff_cap: float = 10.0
    case_concurrency: int = 4


def backoff_delay(
    attempt: int, base: float, cap: float, rng: random.Random | None = None
) -> float:
    """'Full jitter' exponential backoff: uniform(0, min(cap, base * 2**(attempt-1)))."""
    ceiling = min(cap, base * 2 ** max(0, attempt - 1))
    return (rng or random).uniform(0, ceiling)


class EvaluationService:
    def __init__(
        self,
        store: SubmissionStore,
        sandbox: Sandbox,
        *,
        config: ServiceConfig | None = None,
        policy: Policy | None = None,
        metrics: Metrics | None = None,
    ) -> None:
        self.store = store
        self.sandbox = sandbox
        self.config = config or ServiceConfig()
        self.policy = policy or Policy()
        self.metrics = metrics or Metrics()
        self._queue: asyncio.Queue[str] = asyncio.Queue(maxsize=self.config.queue_size)
        self._workers: list[asyncio.Task[None]] = []
        self._closing = False

    # ---------------- lifecycle ----------------
    async def start(self) -> None:
        """Re-enqueue work that was in flight when the previous process died, then spawn workers."""
        for rec in await self.store.list_unfinished():
            try:
                self._queue.put_nowait(rec.id)
                await self.store.update(rec.id, status=Status.QUEUED)
                self.metrics.inc("jobs_recovered_total")
            except asyncio.QueueFull:
                log.warning("queue full during recovery; %s stays pending", rec.id)
                break
        self._workers = [
            asyncio.create_task(self._worker(), name=f"evalforge-worker-{i}")
            for i in range(self.config.workers)
        ]

    async def stop(self, *, drain: bool = True, timeout: float = 30.0) -> None:
        """Stop accepting work, optionally let the queue drain, then cancel workers.

        Jobs cut short remain QUEUED/RUNNING in the store and are recovered on next start.
        """
        self._closing = True
        if drain:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._queue.join(), timeout)
        for task in self._workers:
            task.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()

    # ---------------- public API ----------------
    @property
    def queue_depth(self) -> int:
        return self._queue.qsize()

    async def submit(
        self, request: SubmissionRequest, *, idempotency_key: str | None = None
    ) -> SubmissionRecord:
        if self._closing:
            raise ServiceClosed
        if self._queue.full():
            self.metrics.inc("submissions_rejected_total", reason="queue_full")
            raise QueueFull
        record, created = await self.store.create(
            SubmissionRecord.new(request.to_dict(), idempotency_key)
        )
        if not created:
            self.metrics.inc("submissions_deduplicated_total")
            return record
        try:
            self._queue.put_nowait(record.id)
        except asyncio.QueueFull:  # lost a race while awaiting the store
            await self.store.update(record.id, status=Status.FAILED, error="queue full")
            self.metrics.inc("submissions_rejected_total", reason="queue_full")
            raise QueueFull from None
        self.metrics.inc("submissions_accepted_total")
        return record

    async def get(self, submission_id: str) -> SubmissionRecord | None:
        return await self.store.get(submission_id)

    async def wait(
        self, submission_id: str, *, timeout: float = 30.0, poll: float = 0.05
    ) -> SubmissionRecord:
        """Convenience for tests/CLI: poll until the job is finished."""
        deadline = time.monotonic() + timeout
        while True:
            rec = await self.store.get(submission_id)
            if rec is None:
                raise KeyError(submission_id)
            if rec.status.finished:
                return rec
            if time.monotonic() > deadline:
                raise TimeoutError(f"{submission_id} not finished after {timeout}s")
            await asyncio.sleep(poll)

    # ---------------- internals ----------------
    async def _worker(self) -> None:
        while True:
            sid = await self._queue.get()
            try:
                await self._process(sid)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("unexpected error while processing %s", sid)
            finally:
                self._queue.task_done()

    async def _process(self, sid: str) -> None:
        rec = await self.store.get(sid)
        if rec is None or rec.status.finished:
            return
        request = SubmissionRequest.from_dict(rec.request)
        cfg = self.config
        started = time.monotonic()

        for attempt in range(rec.attempts + 1, cfg.max_attempts + 1):
            await self.store.update(sid, status=Status.RUNNING, attempts=attempt)
            try:
                async with asyncio.timeout(cfg.job_timeout):
                    report = await grade(
                        self.sandbox, request, policy=self.policy,
                        case_concurrency=cfg.case_concurrency,
                    )  # fmt: skip
            except (SandboxError, TimeoutError) as exc:
                log.warning("attempt %d/%d for %s failed: %s", attempt, cfg.max_attempts, sid, exc)
                self.metrics.inc("job_attempt_failures_total")
                if attempt < cfg.max_attempts:
                    await asyncio.sleep(backoff_delay(attempt, cfg.backoff_base, cfg.backoff_cap))
                    continue
                await self.store.update(
                    sid, status=Status.FAILED, error=f"{type(exc).__name__}: {exc}"
                )
                self.metrics.inc("jobs_total", status="failed")
                return
            await self.store.update(sid, status=Status.DONE, report=report.to_dict(), error=None)
            self.metrics.inc("jobs_total", status="done")
            self.metrics.inc("verdicts_total", verdict=report.verdict.value)
            self.metrics.inc("job_seconds_sum", time.monotonic() - started)
            return

        # Recovered job that had already used all of its attempts.
        await self.store.update(sid, status=Status.FAILED, error="max attempts exceeded")
        self.metrics.inc("jobs_total", status="failed")

import asyncio
import random

import pytest

from evalforge.metrics import Metrics
from evalforge.models import SubmissionRecord, Status, Verdict
from evalforge.scheduler import (
    EvaluationService,
    QueueFull,
    ServiceClosed,
    ServiceConfig,
    backoff_delay,
)
from evalforge.store import InMemoryStore
from helpers import FakeSandbox, make_request

FAST = dict(backoff_base=0.001, backoff_cap=0.002)


def service(sandbox=None, store=None, **cfg):
    return EvaluationService(
        store or InMemoryStore(), sandbox or FakeSandbox(), config=ServiceConfig(**{**FAST, **cfg})
    )


def test_job_runs_to_completion():
    async def go():
        svc = service()
        await svc.start()
        rec = await svc.submit(make_request())
        done = await svc.wait(rec.id)
        await svc.stop()
        assert done.status is Status.DONE
        assert done.report["verdict"] == Verdict.ACCEPTED
        assert svc.metrics.get("jobs_total", status="done") == 1

    asyncio.run(go())


def test_idempotency_key_returns_same_job_and_runs_once():
    async def go():
        sb = FakeSandbox()
        svc = service(sb)
        await svc.start()
        a = await svc.submit(make_request(), idempotency_key="k")
        b = await svc.submit(make_request(), idempotency_key="k")
        await svc.wait(a.id)
        await svc.stop()
        assert a.id == b.id and sb.calls == 1

    asyncio.run(go())


def test_backpressure_when_queue_is_full():
    async def go():
        svc = service(queue_size=2)          # workers not started: nothing drains
        await svc.submit(make_request())
        await svc.submit(make_request())
        with pytest.raises(QueueFull):
            await svc.submit(make_request())
        assert svc.metrics.get("submissions_rejected_total", reason="queue_full") == 1

    asyncio.run(go())


def test_infrastructure_failures_are_retried_then_succeed():
    async def go():
        sb = FakeSandbox(fail_times=2)
        svc = service(sb, max_attempts=3)
        await svc.start()
        rec = await svc.submit(make_request())
        done = await svc.wait(rec.id)
        await svc.stop()
        assert done.status is Status.DONE and done.attempts == 3

    asyncio.run(go())


def test_exhausted_retries_mark_job_failed_not_wrong():
    async def go():
        svc = service(FakeSandbox(fail_times=99), max_attempts=2)
        await svc.start()
        rec = await svc.submit(make_request())
        done = await svc.wait(rec.id)
        await svc.stop()
        assert done.status is Status.FAILED and "SandboxError" in done.error
        assert done.report is None

    asyncio.run(go())


def test_job_timeout_counts_as_infrastructure_failure():
    async def go():
        svc = service(FakeSandbox(delay=1.0), max_attempts=1, job_timeout=0.05)
        await svc.start()
        rec = await svc.submit(make_request())
        done = await svc.wait(rec.id)
        await svc.stop(drain=False)
        assert done.status is Status.FAILED and "TimeoutError" in done.error

    asyncio.run(go())


def test_worker_pool_bounds_concurrency():
    async def go():
        sb = FakeSandbox(delay=0.02)
        svc = service(sb, workers=2, case_concurrency=1)
        await svc.start()
        ids = [(await svc.submit(make_request())).id for _ in range(8)]
        for i in ids:
            await svc.wait(i)
        await svc.stop()
        assert sb.max_active == 2

    asyncio.run(go())


def test_case_concurrency_is_bounded_per_submission():
    async def go():
        sb = FakeSandbox(delay=0.02)
        svc = service(sb, workers=1, case_concurrency=3)
        await svc.start()
        rec = await svc.submit(make_request(n=9))
        await svc.wait(rec.id)
        await svc.stop()
        assert sb.max_active == 3

    asyncio.run(go())


def test_closed_service_rejects_new_work():
    async def go():
        svc = service()
        await svc.start()
        await svc.stop()
        with pytest.raises(ServiceClosed):
            await svc.submit(make_request())

    asyncio.run(go())


def test_unfinished_jobs_are_recovered_after_restart():
    async def go():
        store = InMemoryStore()
        orphan = SubmissionRecord.new(make_request().to_dict())
        orphan.status = Status.RUNNING            # process "crashed" mid-job
        orphan.attempts = 1
        await store.create(orphan)

        svc = service(store=store)
        await svc.start()
        done = await svc.wait(orphan.id)
        await svc.stop()
        assert done.status is Status.DONE
        assert svc.metrics.get("jobs_recovered_total") == 1

    asyncio.run(go())


def test_backoff_is_bounded_and_jittered():
    rng = random.Random(7)
    for attempt in range(1, 12):
        d = backoff_delay(attempt, base=0.5, cap=10.0, rng=rng)
        assert 0 <= d <= min(10.0, 0.5 * 2 ** (attempt - 1))
    assert len({backoff_delay(5, 0.5, 10.0, rng) for _ in range(20)}) > 1


def test_metrics_render_prometheus_text():
    m = Metrics()
    m.inc("jobs_total", status="done")
    m.inc("jobs_total", status="done")
    m.inc("quote", v='a"b')
    text = m.render({"queue_depth": 3.0})
    assert 'evalforge_jobs_total{status="done"} 2.0' in text
    assert 'v="a\\"b"' in text
    assert "evalforge_queue_depth 3.0" in text

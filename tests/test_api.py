import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from evalforge.api import create_app  # noqa: E402
from evalforge.config import Settings  # noqa: E402
from evalforge.scheduler import EvaluationService, ServiceConfig  # noqa: E402
from evalforge.store import InMemoryStore  # noqa: E402
from helpers import FakeSandbox  # noqa: E402

BODY = {"code": "print(1)", "tests": [{"name": "t", "input": "", "expected": "1"}]}


def client(api_key=None, queue_size=16, sandbox=None):
    svc = EvaluationService(
        InMemoryStore(), sandbox or FakeSandbox(),
        config=ServiceConfig(queue_size=queue_size, backoff_base=0.001),
    )
    return TestClient(create_app(Settings(api_key=api_key), svc))


def poll(c, sid, headers=None):
    for _ in range(100):
        r = c.get(f"/v1/submissions/{sid}", headers=headers)
        if r.json()["status"] in ("done", "failed"):
            return r.json()
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_submit_and_fetch_result():
    with client() as c:
        r = c.post("/v1/submissions", json=BODY)
        assert r.status_code == 202 and r.headers["location"].endswith(r.json()["id"])
        result = poll(c, r.json()["id"])
        assert result["report"]["verdict"] == "accepted"


def test_validation_and_ceilings():
    with client() as c:
        assert c.post("/v1/submissions", json={**BODY, "tests": []}).status_code == 422
        big = {**BODY, "limits": {"memory_mb": 99999}}
        assert c.post("/v1/submissions", json=big).status_code == 422


def test_api_key_is_enforced():
    with client(api_key="s3cret") as c:
        assert c.post("/v1/submissions", json=BODY).status_code == 401
        ok = c.post("/v1/submissions", json=BODY, headers={"X-API-Key": "s3cret"})
        assert ok.status_code == 202
        assert c.get("/healthz").status_code == 200       # probes stay open


def test_idempotency_key_header():
    with client() as c:
        h = {"Idempotency-Key": "abc"}
        a = c.post("/v1/submissions", json=BODY, headers=h).json()["id"]
        b = c.post("/v1/submissions", json=BODY, headers=h).json()["id"]
        assert a == b


def test_unknown_submission_is_404_and_metrics_exposed():
    with client() as c:
        assert c.get("/v1/submissions/nope").status_code == 404
        assert "evalforge_queue_depth" in c.get("/metrics").text

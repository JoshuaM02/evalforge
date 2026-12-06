"""HTTP API (FastAPI). Thin by design: validation and status codes only."""

import secrets
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from evalforge.bootstrap import build_service
from evalforge.config import Settings
from evalforge.models import Limits, SubmissionRequest, TestCase
from evalforge.scheduler import EvaluationService, QueueFull, ServiceClosed


class CaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    input: str = Field(default="", max_length=1_000_000)
    expected: str = Field(max_length=1_000_000)
    visible: bool = False


class LimitsIn(BaseModel):
    cpu_seconds: float = Field(default=2.0, gt=0)
    wall_seconds: float = Field(default=5.0, gt=0)
    memory_mb: int = Field(default=256, ge=32)
    max_output_bytes: int = Field(default=64 * 1024, ge=1, le=10_000_000)


class SubmissionIn(BaseModel):
    code: str = Field(min_length=1)
    tests: list[CaseIn] = Field(min_length=1)
    limits: LimitsIn = Field(default_factory=LimitsIn)
    comparator: Literal["exact", "lines", "tokens", "float"] = "tokens"


class SubmissionOut(BaseModel):
    id: str
    status: str
    attempts: int
    created_at: float
    updated_at: float
    report: dict[str, Any] | None = None
    error: str | None = None


def _require_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    expected: str | None = request.app.state.settings.api_key
    if expected and not (x_api_key and secrets.compare_digest(x_api_key, expected)):
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


def _service(request: Request) -> EvaluationService:
    service: EvaluationService = request.app.state.service
    return service


def create_app(
    settings: Settings | None = None, service: EvaluationService | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    svc = service or build_service(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
        await svc.start()
        try:
            yield
        finally:
            await svc.stop(drain=True, timeout=30)
            await svc.store.close()

    app = FastAPI(title="EvalForge", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.service = svc

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"status": "ok", "queue_depth": svc.queue_depth}

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        body = svc.metrics.render({"queue_depth": float(svc.queue_depth)})
        return Response(body, media_type="text/plain; version=0.0.4")

    @app.post("/v1/submissions", status_code=202, dependencies=[Depends(_require_key)])
    async def create_submission(
        body: SubmissionIn,
        response: Response,
        service: EvaluationService = Depends(_service),
        idempotency_key: str | None = Header(default=None, max_length=200),
    ) -> SubmissionOut:
        if len(body.code) > settings.max_code_chars:
            raise HTTPException(422, f"code exceeds {settings.max_code_chars} characters")
        if len(body.tests) > settings.max_tests:
            raise HTTPException(422, f"at most {settings.max_tests} tests per submission")
        lim = body.limits
        if (
            lim.cpu_seconds > settings.max_cpu_seconds
            or lim.wall_seconds > settings.max_wall_seconds
            or lim.memory_mb > settings.max_memory_mb
        ):
            raise HTTPException(422, "requested limits exceed this server's ceilings")

        request = SubmissionRequest(
            code=body.code,
            tests=tuple(TestCase(c.name, c.input, c.expected, c.visible) for c in body.tests),
            limits=Limits(**lim.model_dump()),
            comparator=body.comparator,
        )
        try:
            record = await service.submit(request, idempotency_key=idempotency_key)
        except QueueFull:
            raise HTTPException(
                429, "queue is full", headers={"Retry-After": "5"}
            ) from None
        except ServiceClosed:
            raise HTTPException(503, "service is shutting down") from None
        response.headers["Location"] = f"/v1/submissions/{record.id}"
        return SubmissionOut(**_public(record))

    @app.get(
        "/v1/submissions/{submission_id}",
        dependencies=[Depends(_require_key)],
    )
    async def get_submission(
        submission_id: str, service: EvaluationService = Depends(_service)
    ) -> SubmissionOut:
        record = await service.get(submission_id)
        if record is None:
            raise HTTPException(404, "unknown submission")
        return SubmissionOut(**_public(record))

    return app


def _public(record: Any) -> dict[str, Any]:
    return {
        "id": record.id,
        "status": record.status.value,
        "attempts": record.attempts,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "report": record.report,
        "error": record.error,
    }

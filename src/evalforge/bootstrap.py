"""Composition root: the only place that wires concrete classes together."""

from __future__ import annotations

from evalforge.config import Settings
from evalforge.sandbox import DockerSandbox, Sandbox, SubprocessSandbox
from evalforge.scheduler import EvaluationService, ServiceConfig
from evalforge.store import InMemoryStore, SqliteStore, SubmissionStore


def build_sandbox(settings: Settings) -> Sandbox:
    if settings.sandbox == "docker":
        return DockerSandbox(image=settings.docker_image)
    if settings.sandbox == "subprocess":
        return SubprocessSandbox()
    raise ValueError(f"unknown sandbox {settings.sandbox!r}")


def build_store(settings: Settings) -> SubmissionStore:
    return InMemoryStore() if settings.db_path == ":memory:" else SqliteStore(settings.db_path)


def build_service(settings: Settings) -> EvaluationService:
    return EvaluationService(
        build_store(settings),
        build_sandbox(settings),
        config=ServiceConfig(workers=settings.workers, queue_size=settings.queue_size),
    )

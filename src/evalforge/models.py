"""Core domain types. Pure data: no I/O and no framework imports."""

from __future__ import annotations

import enum
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any


class Verdict(enum.StrEnum):
    ACCEPTED = "accepted"
    WRONG_ANSWER = "wrong_answer"
    TIME_LIMIT = "time_limit_exceeded"
    MEMORY_LIMIT = "memory_limit_exceeded"
    OUTPUT_LIMIT = "output_limit_exceeded"
    RUNTIME_ERROR = "runtime_error"
    COMPILE_ERROR = "compile_error"
    REJECTED = "rejected_by_policy"


class Status(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"  # infrastructure failure; says nothing about the submitted code

    @property
    def finished(self) -> bool:
        return self in (Status.DONE, Status.FAILED)


@dataclass(frozen=True, slots=True)
class Limits:
    """Per-test-case resource limits."""

    cpu_seconds: float = 2.0
    wall_seconds: float = 5.0
    memory_mb: int = 256
    max_output_bytes: int = 64 * 1024
    max_file_bytes: int = 1024 * 1024

    def __post_init__(self) -> None:
        if self.cpu_seconds <= 0 or self.wall_seconds <= 0:
            raise ValueError("time limits must be positive")
        if self.memory_mb < 32:
            raise ValueError("memory_mb must be >= 32 (the interpreter needs headroom)")
        if self.max_output_bytes < 1 or self.max_file_bytes < 0:
            raise ValueError("output/file limits must be positive")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Limits:
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})


@dataclass(frozen=True, slots=True)
class TestCase:
    """One stdin/stdout check. Hidden by default so feedback cannot leak the answers."""

    __test__ = False  # stop pytest from trying to collect this as a test class

    name: str
    input: str
    expected: str
    visible: bool = False

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TestCase:
        return cls(
            name=str(data["name"]),
            input=str(data.get("input", "")),
            expected=str(data["expected"]),
            visible=bool(data.get("visible", False)),
        )


@dataclass(frozen=True, slots=True)
class SubmissionRequest:
    code: str
    tests: tuple[TestCase, ...]
    limits: Limits = field(default_factory=Limits)
    comparator: str = "tokens"

    def __post_init__(self) -> None:
        if not self.tests:
            raise ValueError("at least one test case is required")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SubmissionRequest:
        tests: Sequence[Mapping[str, Any]] = data["tests"]
        return cls(
            code=data["code"],
            tests=tuple(TestCase.from_dict(t) for t in tests),
            limits=Limits.from_dict(data.get("limits", {})),
            comparator=data.get("comparator", "tokens"),
        )


@dataclass(slots=True)
class ExecutionResult:
    """What a sandbox observed while running one program once."""

    returncode: int | None
    stdout: str
    stderr: str
    wall_time: float
    timed_out: bool = False
    cpu_exceeded: bool = False
    oom: bool = False
    output_truncated: bool = False


@dataclass(frozen=True, slots=True)
class CaseResult:
    name: str
    verdict: Verdict
    wall_time: float
    detail: str = ""


@dataclass(slots=True)
class GradeReport:
    verdict: Verdict
    passed: int
    total: int
    cases: list[CaseResult] = field(default_factory=list)
    analysis: dict[str, Any] | None = None
    message: str = ""

    @property
    def score(self) -> float:
        return self.passed / self.total if self.total else 0.0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["score"] = self.score
        return data


@dataclass(slots=True)
class SubmissionRecord:
    """Persistent job state. `request`/`report` are JSON-compatible dicts."""

    id: str
    status: Status
    request: dict[str, Any]
    created_at: float
    updated_at: float
    report: dict[str, Any] | None = None
    error: str | None = None
    attempts: int = 0
    idempotency_key: str | None = None

    @classmethod
    def new(cls, request: dict[str, Any], idempotency_key: str | None = None) -> SubmissionRecord:
        now = time.time()
        return cls(
            id=uuid.uuid4().hex,
            status=Status.QUEUED,
            request=request,
            created_at=now,
            updated_at=now,
            idempotency_key=idempotency_key,
        )

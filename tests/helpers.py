"""Shared test doubles. Plain functions (no fixtures) keep tests easy to read and run."""

from __future__ import annotations

import asyncio

from evalforge.models import ExecutionResult, Limits, SubmissionRequest, TestCase
from evalforge.sandbox.base import SandboxError


def make_request(code: str = "print(1)", expected: str = "1", n: int = 1, **kw) -> SubmissionRequest:  # type: ignore[no-untyped-def]
    tests = tuple(TestCase(f"t{i}", "", expected) for i in range(n))
    return SubmissionRequest(code=code, tests=tests, **kw)


class FakeSandbox:
    """Deterministic sandbox: prints `stdout`, optionally fails the first `fail_times` calls."""

    def __init__(self, stdout: str = "1\n", fail_times: int = 0, delay: float = 0.0) -> None:
        self.stdout, self.fail_times, self.delay = stdout, fail_times, delay
        self.calls = 0
        self.active = 0
        self.max_active = 0

    async def run(self, code: str, stdin: str, limits: Limits) -> ExecutionResult:
        self.calls += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(self.delay)
            if self.calls <= self.fail_times:
                raise SandboxError("simulated infrastructure failure")
            return ExecutionResult(returncode=0, stdout=self.stdout, stderr="", wall_time=0.001)
        finally:
            self.active -= 1

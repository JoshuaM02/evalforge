"""Sandbox contract. Implement `Sandbox` to add a new isolation backend."""

from __future__ import annotations

from typing import Protocol

from evalforge.models import ExecutionResult, Limits


class SandboxError(RuntimeError):
    """The *infrastructure* failed (cannot spawn, docker down...).

    Never raised because the submitted code misbehaved; that is a verdict.
    The scheduler retries these with backoff.
    """


class Sandbox(Protocol):
    async def run(self, code: str, stdin: str, limits: Limits) -> ExecutionResult: ...

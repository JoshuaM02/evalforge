"""Run one subprocess with a wall clock, capped output, and whole-group kill."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from evalforge.sandbox.base import SandboxError

_CHUNK = 64 * 1024
_REAP_GRACE = 2.0  # seconds to wait for pipes to close after the kill


@dataclass(slots=True)
class RawResult:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    wall_time: float
    timed_out: bool
    output_truncated: bool


class _Capture:
    """Accumulates stream bytes up to `cap`; flags (and reports) overflow."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.buf = bytearray()
        self.truncated = False

    async def pump(self, stream: asyncio.StreamReader, on_overflow: Callable[[], None]) -> None:
        while chunk := await stream.read(_CHUNK):
            room = self.cap - len(self.buf)
            if room > 0:
                self.buf += chunk[:room]
            if len(chunk) > room:
                self.truncated = True
                on_overflow()  # stop a flooding program immediately
                return


async def run_capped(
    argv: Sequence[str],
    *,
    stdin: bytes,
    wall_seconds: float,
    max_output_bytes: int,
    cwd: str,
    env: Mapping[str, str],
    on_kill: Callable[[], None] | None = None,
) -> RawResult:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=dict(env),
            start_new_session=True,  # own process group => we can kill grandchildren too
        )
    except OSError as exc:
        raise SandboxError(f"cannot spawn {argv[0]!r}: {exc}") from exc

    assert proc.stdin and proc.stdout and proc.stderr

    def kill() -> None:
        # The group id equals proc.pid and cannot be recycled while any member lives.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        if on_kill:
            on_kill()

    async def feed() -> None:
        try:
            if stdin:
                proc.stdin.write(stdin)  # type: ignore[union-attr]
                await proc.stdin.drain()  # type: ignore[union-attr]
        except (BrokenPipeError, ConnectionResetError):
            pass  # program exited without reading its input; not our problem
        finally:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
                proc.stdin.close()  # type: ignore[union-attr]

    out, err = _Capture(max_output_bytes), _Capture(max_output_bytes)
    pumps = [
        asyncio.create_task(out.pump(proc.stdout, kill)),
        asyncio.create_task(err.pump(proc.stderr, kill)),
    ]
    started = time.monotonic()
    timed_out = False
    try:
        try:
            async with asyncio.timeout(wall_seconds):
                await asyncio.gather(feed(), proc.wait())
        except TimeoutError:
            timed_out = True
        finally:
            kill()
            await proc.wait()
        wall = time.monotonic() - started
        # Pipes normally hit EOF immediately after the kill; bound the wait in case a
        # grandchild escaped the process group and still holds them open.
        _, pending = await asyncio.wait(pumps, timeout=_REAP_GRACE)
        for task in pending:
            task.cancel()
    except BaseException:
        for task in pumps:
            task.cancel()
        raise

    return RawResult(
        returncode=proc.returncode,
        stdout=bytes(out.buf),
        stderr=bytes(err.buf),
        wall_time=wall,
        timed_out=timed_out,
        output_truncated=out.truncated or err.truncated,
    )

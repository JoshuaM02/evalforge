"""Local sandbox: rlimits + process group + scrubbed env + throwaway cwd.

Good for development, CI, and trusted-ish workloads. It does NOT hide the host
filesystem or network from the program. For hostile code run the whole service
inside a locked-down container, or use `DockerSandbox`.
"""

from __future__ import annotations

import math
import signal
import sys
import tempfile
from pathlib import Path

from evalforge.models import ExecutionResult, Limits
from evalforge.sandbox._process import RawResult, run_capped

_LAUNCHER = Path(__file__).with_name("_launcher.py")
_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "PYTHONHASHSEED": "0",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUNBUFFERED": "1",
}


def to_result(raw: RawResult, *, cpu_signal_rc: int, oom_rc: int | None = None) -> ExecutionResult:
    stdout = raw.stdout.decode("utf-8", errors="replace")
    stderr = raw.stderr.decode("utf-8", errors="replace")
    failed = raw.returncode not in (0, None)
    oom = failed and (
        "MemoryError" in stderr or (oom_rc is not None and raw.returncode == oom_rc)
    )
    return ExecutionResult(
        returncode=raw.returncode,
        stdout=stdout,
        stderr=stderr,
        wall_time=raw.wall_time,
        timed_out=raw.timed_out,
        cpu_exceeded=raw.returncode == cpu_signal_rc,
        oom=bool(oom) and not raw.timed_out,
        output_truncated=raw.output_truncated,
    )


class SubprocessSandbox:
    def __init__(self, python: str | None = None) -> None:
        self._python = python or sys.executable

    async def run(self, code: str, stdin: str, limits: Limits) -> ExecutionResult:
        with tempfile.TemporaryDirectory(prefix="evalforge-") as workdir:
            script = Path(workdir) / "main.py"
            script.write_text(code, encoding="utf-8")
            argv = [
                self._python, "-I", str(_LAUNCHER),
                str(math.ceil(limits.cpu_seconds)),
                str(limits.memory_mb * 1024 * 1024),
                str(limits.max_file_bytes),
                "--",
                self._python, "-I", "-B", str(script),
            ]  # fmt: skip
            raw = await run_capped(
                argv,
                stdin=stdin.encode(),
                wall_seconds=limits.wall_seconds,
                max_output_bytes=limits.max_output_bytes,
                cwd=workdir,
                env=_ENV,
            )
        return to_result(raw, cpu_signal_rc=-signal.SIGXCPU)

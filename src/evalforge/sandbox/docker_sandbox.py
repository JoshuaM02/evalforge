"""Container sandbox: no network, read-only rootfs, dropped caps, hard cgroup limits."""

from __future__ import annotations

import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from evalforge.models import ExecutionResult, Limits
from evalforge.sandbox._process import run_capped
from evalforge.sandbox.subprocess_sandbox import to_result

_CPU_SIGNAL_RC = 128 + 24  # SIGXCPU as reported by the container runtime
_OOM_RC = 137  # SIGKILL; with a memory cgroup this is almost always the OOM killer


class DockerSandbox:
    def __init__(
        self,
        image: str = "python:3.12-slim",
        *,
        docker_bin: str = "docker",
        cpus: float = 1.0,
        pids_limit: int = 64,
    ) -> None:
        self._image = image
        self._docker = docker_bin
        self._cpus = cpus
        self._pids = pids_limit

    def _kill_container(self, name: str) -> None:
        # Killing the `docker` client does not stop the container; ask the daemon.
        subprocess.Popen(  # noqa: S603
            [self._docker, "kill", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    async def run(self, code: str, stdin: str, limits: Limits) -> ExecutionResult:
        name = f"evalforge-{uuid.uuid4().hex[:12]}"
        mem = f"{limits.memory_mb}m"
        with tempfile.TemporaryDirectory(prefix="evalforge-") as workdir:
            os.chmod(workdir, 0o755)  # container runs as `nobody`
            script = Path(workdir) / "main.py"
            script.write_text(code, encoding="utf-8")
            script.chmod(0o644)
            argv = [
                self._docker, "run", "--rm", "-i", "--name", name,
                "--network", "none",
                "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
                "--memory", mem, "--memory-swap", mem,
                "--cpus", str(self._cpus),
                "--pids-limit", str(self._pids),
                "--ulimit", f"cpu={int(limits.cpu_seconds) + 1}:{int(limits.cpu_seconds) + 1}",
                "--ulimit", f"fsize={limits.max_file_bytes}:{limits.max_file_bytes}",
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges",
                "--user", "65534:65534",
                "-v", f"{workdir}:/work:ro", "-w", "/work",
                self._image, "python", "-I", "-B", "main.py",
            ]  # fmt: skip
            raw = await run_capped(
                argv,
                stdin=stdin.encode(),
                # Container start-up is slow; give the daemon a little extra wall time.
                wall_seconds=limits.wall_seconds + 2.0,
                max_output_bytes=limits.max_output_bytes,
                cwd=workdir,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
                on_kill=lambda: self._kill_container(name),
            )
        return to_result(raw, cpu_signal_rc=_CPU_SIGNAL_RC, oom_rc=_OOM_RC)

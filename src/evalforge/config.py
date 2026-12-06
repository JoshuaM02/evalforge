"""12-factor settings, read from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    sandbox: str = "subprocess"  # "subprocess" | "docker"
    docker_image: str = "python:3.12-slim"
    db_path: str = ":memory:"  # ":memory:" => volatile in-memory store
    workers: int = 4
    queue_size: int = 256
    api_key: str | None = None
    # Hard server-side ceilings: clients may ask for less, never more.
    max_cpu_seconds: float = 10.0
    max_wall_seconds: float = 30.0
    max_memory_mb: int = 1024
    max_code_chars: int = 100_000
    max_tests: int = 200

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        d = cls()
        return cls(
            sandbox=e.get("EVALFORGE_SANDBOX", d.sandbox),
            docker_image=e.get("EVALFORGE_DOCKER_IMAGE", d.docker_image),
            db_path=e.get("EVALFORGE_DB", d.db_path),
            workers=int(e.get("EVALFORGE_WORKERS", d.workers)),
            queue_size=int(e.get("EVALFORGE_QUEUE_SIZE", d.queue_size)),
            api_key=e.get("EVALFORGE_API_KEY") or None,
            max_cpu_seconds=float(e.get("EVALFORGE_MAX_CPU_SECONDS", d.max_cpu_seconds)),
            max_wall_seconds=float(e.get("EVALFORGE_MAX_WALL_SECONDS", d.max_wall_seconds)),
            max_memory_mb=int(e.get("EVALFORGE_MAX_MEMORY_MB", d.max_memory_mb)),
            max_code_chars=int(e.get("EVALFORGE_MAX_CODE_CHARS", d.max_code_chars)),
            max_tests=int(e.get("EVALFORGE_MAX_TESTS", d.max_tests)),
        )

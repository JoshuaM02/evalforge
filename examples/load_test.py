"""End-to-end smoke/load test: SQLite store + real sandbox + worker pool.

    python examples/load_test.py 60
"""

import asyncio
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from evalforge.models import Limits, SubmissionRequest, TestCase
from evalforge.sandbox import SubprocessSandbox
from evalforge.scheduler import EvaluationService, ServiceConfig
from evalforge.store import SqliteStore

PROGRAMS = {
    "good": ("print(sum(map(int, input().split())))", "1 2 3\n", "6"),
    "wrong": ("print(0)", "1 2 3\n", "6"),
    "loop": ("while True: pass", "", "x"),
    "crash": ("1/0", "", "x"),
}


async def main(n: int) -> None:
    limits = Limits(cpu_seconds=1, wall_seconds=1.5, memory_mb=128)
    with tempfile.TemporaryDirectory() as d:
        svc = EvaluationService(
            SqliteStore(str(Path(d) / "jobs.db")),
            SubprocessSandbox(),
            config=ServiceConfig(workers=8, queue_size=n),
        )
        await svc.start()
        t0 = time.monotonic()
        names = list(PROGRAMS)
        ids = []
        for i in range(n):
            code, stdin, expected = PROGRAMS[names[i % len(names)]]
            req = SubmissionRequest(code, (TestCase("t", stdin, expected),), limits)
            ids.append((names[i % len(names)], (await svc.submit(req)).id))
        results = [(name, await svc.wait(sid, timeout=120)) for name, sid in ids]
        elapsed = time.monotonic() - t0
        await svc.stop()

    tally = Counter((name, r.report["verdict"] if r.report else r.status.value) for name, r in results)
    for (name, verdict), count in sorted(tally.items()):
        print(f"{name:>6} -> {verdict:<24} x{count}")
    print(f"\n{n} submissions in {elapsed:.1f}s ({n / elapsed:.1f}/s) with 8 workers")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 40))

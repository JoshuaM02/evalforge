# EvalForge

**Safely grade untrusted Python, whether written by students, candidates, or LLMs, at scale.**

AI labs, hiring platforms, coding-education sites, and RLHF/eval pipelines all share one problem:
you must *execute code you don't trust*, thousands of times, without it hanging your servers,
eating your RAM, leaking your tests, or taking down the queue. EvalForge is a small, auditable
backend that solves exactly that.

* **Sandboxed execution**: CPU/memory/file/output limits, wall-clock timeout, process-group kill
* **Precise verdicts**: `accepted`, `wrong_answer`, `time_limit_exceeded`, `memory_limit_exceeded`, `output_limit_exceeded`, `runtime_error`, `compile_error`, `rejected_by_policy`
* **Production job system**: bounded queue + backpressure (429), worker pool, retries with jitter, idempotency keys, crash recovery, graceful shutdown
* **Pluggable**: swap the sandbox (subprocess / Docker / your own), store (memory / SQLite / your own), and output comparator
* **Observable**: Prometheus `/metrics`, health endpoint, structured logs
* **Stdlib-only core**: FastAPI is an optional adapter. Fully typed (`mypy --strict`).

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[api,dev]"

# 1. Grade a file from the CLI
evalforge grade examples/two_sum/solution.py examples/two_sum/tests.json
evalforge grade examples/hostile/infinite_loop.py examples/two_sum/tests.json   # -> time_limit_exceeded

# 2. Run the API
EVALFORGE_API_KEY=dev evalforge serve        # http://127.0.0.1:8000/docs

# 3. Or with Docker
docker compose up --build
```

### API

```bash
curl -s -X POST localhost:8000/v1/submissions \
  -H 'X-API-Key: dev' -H 'Idempotency-Key: run-42' -H 'Content-Type: application/json' \
  -d '{
    "code": "print(sum(map(int, input().split())))",
    "comparator": "tokens",
    "limits": {"cpu_seconds": 2, "wall_seconds": 5, "memory_mb": 128},
    "tests": [
      {"name": "sample", "input": "1 2 3", "expected": "6", "visible": true},
      {"name": "hidden", "input": "10 20", "expected": "30"}
    ]}'
# -> 202 {"id": "...", "status": "queued", ...}   Location: /v1/submissions/<id>

curl -s -H 'X-API-Key: dev' localhost:8000/v1/submissions/<id>
# -> {"status": "done", "report": {"verdict": "accepted", "passed": 2, "total": 2, "score": 1.0, ...}}
```

| Status | Meaning |
|---|---|
| `202` | accepted (or duplicate `Idempotency-Key`: same job returned) |
| `422` | invalid body, or limits above the server's ceilings |
| `429` + `Retry-After` | queue full, so back off |
| `503` | shutting down |

### As a library

```python
import asyncio
from evalforge import grade, Limits, SubmissionRequest, TestCase
from evalforge.sandbox import SubprocessSandbox

req = SubmissionRequest(
    code="print(int(input()) ** 2)",
    tests=(TestCase("sq", "7\n", "49"),),
    limits=Limits(cpu_seconds=1, wall_seconds=2, memory_mb=128),
)
report = asyncio.run(grade(SubprocessSandbox(), req))
print(report.verdict, report.score)
```

## Configuration (environment)

| Variable | Default | Purpose |
|---|---|---|
| `EVALFORGE_SANDBOX` | `subprocess` | `subprocess` or `docker` |
| `EVALFORGE_DB` | `:memory:` | SQLite path for durable jobs |
| `EVALFORGE_WORKERS` / `EVALFORGE_QUEUE_SIZE` | `4` / `256` | concurrency and backpressure |
| `EVALFORGE_API_KEY` | unset | enables `X-API-Key` auth |
| `EVALFORGE_MAX_CPU_SECONDS` / `_WALL_SECONDS` / `_MEMORY_MB` | `10` / `30` / `1024` | hard ceilings per test |
| `EVALFORGE_DOCKER_IMAGE` | `python:3.12-slim` | image for the Docker sandbox |

## Security model (please read)

| | `SubprocessSandbox` | `DockerSandbox` |
|---|---|---|
| CPU / wall / output / file limits | yes | yes |
| Memory limit | `RLIMIT_AS` (virtual) | cgroup (real RSS) |
| Kills forked children | yes (process group) | yes (`docker kill`) |
| Network isolation | no | `--network none` |
| Filesystem isolation | no (scrubbed env + temp cwd only) | read-only rootfs, `/work` read-only |
| Privileges | same UID as service | `nobody`, all caps dropped, `no-new-privileges` |
| Use for | dev, CI, trusted-ish code | **untrusted code** |

If you run untrusted code with `SubprocessSandbox`, run the whole service in a locked-down container/VM
with egress blocked (see `docker-compose.yml`). Details and limitations: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Extending

* **New sandbox**: implement `async def run(code, stdin, limits) -> ExecutionResult` (see `sandbox/base.py`).
* **New comparator**: add a `(expected, actual) -> bool` to `comparators._REGISTRY`.
* **New store**: implement the 5-method `SubmissionStore` protocol (`store.py`); the contract test in
  `tests/test_store.py` is reusable.

## Development

```bash
make lint type test cov
python examples/load_test.py 60     # end-to-end: SQLite + real sandbox + 8 workers
```

Looking for something to work on? See the **Good first issues** table in [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT

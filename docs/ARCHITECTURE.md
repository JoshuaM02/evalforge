# Architecture & design decisions

```mermaid
flowchart LR
    C[Client] -->|POST /v1/submissions| A[FastAPI]
    A -->|validate + ceilings| S[EvaluationService]
    S -->|create / dedupe| ST[(SubmissionStore)]
    S -->|put_nowait| Q[[bounded asyncio.Queue]]
    Q --> W1[worker] & W2[worker] & W3[worker]
    W1 --> G[grade]
    G --> AN[AST analysis + policy]
    G -->|per test case, bounded| SB{{Sandbox}}
    SB --> P[SubprocessSandbox: rlimits + process group]
    SB --> D[DockerSandbox: no network, ro rootfs, cgroups]
    W1 -->|report| ST
    C -->|GET /v1/submissions/id| A --> ST
```

## Decisions

**Verdicts vs. failures.** A hostile program is a *verdict* (`time_limit_exceeded`, ...). A broken
sandbox is a `SandboxError`, which is retried with full-jitter backoff and, if it persists, ends as
`status=failed` with **no verdict**. Mixing the two would let an outage silently fail good submissions.

**Backpressure over buffering.** The queue is bounded. When full, `submit()` raises `QueueFull` and
the API returns `429` + `Retry-After`. An unbounded queue just converts overload into latency and OOMs.

**Idempotency keys.** Clients retry on timeouts. `Idempotency-Key` makes retries safe: the same key
returns the same job and the code runs once (enforced by a UNIQUE index in SQLite).

**Crash recovery.** State lives in the store, the queue holds only IDs. On startup, `QUEUED`/`RUNNING`
rows are re-enqueued, so a `kill -9` loses no accepted work. Grading is idempotent, so re-running is safe.

**No `preexec_fn`.** It is unsafe in multi-threaded processes (we use threads for SQLite). A tiny
launcher script applies `rlimit`s and `exec`s the target instead.

**Process-group kill.** The child is its own session leader; on timeout or output overflow we
`killpg(SIGKILL)`, so forked grandchildren die too (tested).

**Hidden tests don't leak.** Failure details (expected vs. actual) are only returned for tests marked
`visible`. Otherwise an LLM under evaluation could read the answers out of the feedback.

**Server-side ceilings.** Clients may request lower limits but never higher than `EVALFORGE_MAX_*`.

**stdlib-only core.** Easy to audit, embed in notebooks/pipelines, and run anywhere. FastAPI is an
optional edge adapter.

## Known limitations (read before exposing to the internet)

* `SubprocessSandbox` uses rlimits, not namespaces. The program still sees the host filesystem and
  network, and runs as the *same UID* as the service (it can read `/proc/<ppid>/environ`).
  For hostile code use `DockerSandbox`, or run the whole service in a locked-down container/VM.
* `RLIMIT_AS` limits virtual, not resident, memory. Docker's cgroup limit is the accurate one.
* The AST policy is triage, not a security boundary.
* SQLite store = single node. Use a Postgres store (see CONTRIBUTING) for horizontal scale.

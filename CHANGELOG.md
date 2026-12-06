# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/), versioning: [SemVer](https://semver.org/).

## [1.0.0] - 2026-12-06

### Added
- Sandboxed execution: `SubprocessSandbox` (rlimits, process-group kill, scrubbed env) and `DockerSandbox` (no network, read-only rootfs, cgroup limits, dropped capabilities).
- Verdict engine with eight verdicts; hidden tests never leak expected output.
- AST static analysis: per-scope cyclomatic complexity, banned imports, risky-call detection, configurable policy.
- Job system: bounded queue with backpressure, worker pool, full-jitter retries, idempotency keys, crash recovery, graceful shutdown.
- Stores: in-memory and SQLite (WAL).
- FastAPI adapter with API-key auth, server-side limit ceilings, `/healthz` and Prometheus `/metrics`.
- CLI (`evalforge grade`, `evalforge serve`), Docker/Compose files, CI workflow.

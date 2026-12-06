# Contributing

```bash
git clone <repo> && cd evalforge
python -m venv .venv && source .venv/bin/activate
make install        # editable install with api + dev extras
make lint type test
```

Rules of the road:

* Core (`models`, `grader`, `scheduler`, `store`, `sandbox`) stays **stdlib-only**. Framework code lives in `api.py`.
* New behaviour needs a test. Anything that touches the sandbox needs a *hostile* test (a program that tries to misbehave).
* `mypy --strict` and `ruff` must pass. CI enforces both.
* One logical change per PR; explain the *why* in the description.

## Good first issues

| Area | Task |
|---|---|
| Security | Run candidate code under a separate unprivileged UID (`setuid` in `_launcher.py`) so it cannot read the parent's `/proc/<pid>/environ` |
| Security | seccomp-bpf filter in the launcher (block `socket`, `ptrace`, `mount`) |
| Sandbox | gVisor (`runsc`) / Firecracker backend implementing the `Sandbox` protocol |
| Feature | Multi-language support (`Language` strategy: compile + run commands) |
| Feature | Checker programs (special judges) for problems with many valid answers |
| API | Per-API-key rate limits and quotas; `GET /v1/submissions` with cursor pagination |
| Store | PostgreSQL store using `SELECT ... FOR UPDATE SKIP LOCKED` for multi-node workers |
| Observability | OpenTelemetry traces; latency histogram metrics |
| Testing | Fuzz the AST analyzer with Hypothesis-generated programs |

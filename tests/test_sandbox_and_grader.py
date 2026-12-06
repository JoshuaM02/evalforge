"""Integration tests against the real SubprocessSandbox with hostile programs."""

import asyncio
import os
import time

import pytest

from evalforge.analysis import Policy
from evalforge.grader import grade
from evalforge.models import Limits, SubmissionRequest, TestCase, Verdict
from evalforge.sandbox import SubprocessSandbox

pytestmark = pytest.mark.skipif(os.name != "posix", reason="rlimits require POSIX")

FAST = Limits(cpu_seconds=1, wall_seconds=2, memory_mb=128, max_output_bytes=4096)


def run_grade(code: str, tests=None, limits: Limits = FAST, policy: Policy | None = None):
    tests = tests or (TestCase("t", "", "ok"),)
    req = SubmissionRequest(code=code, tests=tuple(tests), limits=limits)
    return asyncio.run(grade(SubprocessSandbox(), req, policy=policy))


def test_accepted():
    assert run_grade("print('ok')").verdict is Verdict.ACCEPTED


def test_stdin_is_delivered():
    r = run_grade("print(input().upper())", [TestCase("t", "abc\n", "ABC")])
    assert r.verdict is Verdict.ACCEPTED


def test_wrong_answer_hides_expected_output_for_hidden_tests():
    r = run_grade("print('nope')")
    assert r.verdict is Verdict.WRONG_ANSWER
    assert r.cases[0].detail == ""


def test_wrong_answer_explains_visible_tests():
    r = run_grade("print('nope')", [TestCase("t", "", "ok", visible=True)])
    assert "expected 'ok'" in r.cases[0].detail


def test_runtime_error():
    assert run_grade("raise SystemExit(3)").verdict is Verdict.RUNTIME_ERROR


def test_infinite_loop_is_killed_quickly():
    t0 = time.monotonic()
    r = run_grade("while True: pass")
    assert r.verdict is Verdict.TIME_LIMIT
    assert time.monotonic() - t0 < 5


def test_sleeping_program_hits_wall_clock_not_cpu():
    r = run_grade("import time; time.sleep(30)")
    assert r.verdict is Verdict.TIME_LIMIT


def test_memory_bomb():
    assert run_grade("x = bytearray(10**9)").verdict is Verdict.MEMORY_LIMIT


def test_output_flood_is_cut_off():
    t0 = time.monotonic()
    r = run_grade("while True: print('A' * 1000)")
    assert r.verdict is Verdict.OUTPUT_LIMIT
    assert time.monotonic() - t0 < 5


def test_compile_error_never_reaches_the_sandbox():
    r = run_grade("def (:")
    assert r.verdict is Verdict.COMPILE_ERROR and r.cases == []


def test_policy_rejection():
    r = run_grade("import socket")
    assert r.verdict is Verdict.REJECTED and "socket" in r.message


def test_environment_is_scrubbed():
    os.environ["EVALFORGE_SECRET"] = "hunter2"
    try:
        code = "import os; print(os.environ.get('EVALFORGE_SECRET', 'absent'))"
        r = run_grade(code, [TestCase("t", "", "absent")])
    finally:
        del os.environ["EVALFORGE_SECRET"]
    assert r.verdict is Verdict.ACCEPTED


def test_cases_run_concurrently_and_results_stay_ordered():
    tests = [TestCase(f"c{i}", f"{i}\n", str(i)) for i in range(8)]
    r = run_grade("print(input())", tests)
    assert [c.name for c in r.cases] == [f"c{i}" for i in range(8)]
    assert r.passed == 8 and r.score == 1.0


def _is_alive(pid: int) -> bool:
    """True if the process is running. A zombie is dead: it only awaits reaping by init."""
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(") ", 1)[1][0] != "Z"
    except FileNotFoundError:
        return False
    except OSError:  # no /proc (e.g. macOS): fall back to a signal probe
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True


def test_forked_children_die_with_the_group():
    code = (
        "import os, time\n"
        "pid = os.fork()\n"
        "if pid == 0:\n"
        "    time.sleep(60)\n"
        "else:\n"
        "    print(pid, flush=True)\n"
        "    time.sleep(60)\n"
    )
    r = asyncio.run(SubprocessSandbox().run(code, "", Limits(1, 1.5, 128, 4096)))
    assert r.timed_out
    child = int(r.stdout.split()[0])
    time.sleep(0.2)
    assert not _is_alive(child)

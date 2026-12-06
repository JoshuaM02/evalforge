"""Turn raw sandbox observations into verdicts."""

from __future__ import annotations

import asyncio

from evalforge.analysis import Policy, analyze, violations
from evalforge.comparators import Comparator, get_comparator
from evalforge.models import (
    CaseResult,
    ExecutionResult,
    GradeReport,
    Limits,
    SubmissionRequest,
    TestCase,
    Verdict,
)
from evalforge.sandbox.base import Sandbox, SandboxError

_DETAIL_MAX = 300


def _clip(text: str, limit: int = _DETAIL_MAX) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "...[truncated]"


def classify(
    result: ExecutionResult, case: TestCase, comparator: Comparator
) -> tuple[Verdict, str]:
    """Map one execution to a verdict. Order matters: the root cause wins."""
    if result.output_truncated:
        return Verdict.OUTPUT_LIMIT, ""
    if result.oom:
        return Verdict.MEMORY_LIMIT, ""
    if result.timed_out or result.cpu_exceeded:
        return Verdict.TIME_LIMIT, ""
    if result.returncode != 0:
        return Verdict.RUNTIME_ERROR, (_clip(result.stderr[-1000:]) if case.visible else "")
    if comparator(case.expected, result.stdout):
        return Verdict.ACCEPTED, ""
    detail = ""
    if case.visible:  # hidden tests never echo expected output
        detail = f"expected {_clip(case.expected, 100)!r}, got {_clip(result.stdout, 100)!r}"
    return Verdict.WRONG_ANSWER, detail


async def _run_case(
    sandbox: Sandbox, code: str, case: TestCase, limits: Limits, comparator: Comparator
) -> CaseResult:
    result = await sandbox.run(code, case.input, limits)
    verdict, detail = classify(result, case, comparator)
    return CaseResult(case.name, verdict, round(result.wall_time, 4), detail)


async def grade(
    sandbox: Sandbox,
    request: SubmissionRequest,
    *,
    policy: Policy | None = None,
    case_concurrency: int = 4,
) -> GradeReport:
    """Grade a submission.

    Raises `SandboxError` if the infrastructure fails; user-code failures are verdicts.
    """
    policy = policy or Policy()
    total = len(request.tests)
    comparator = get_comparator(request.comparator)

    analysis = analyze(request.code)
    if analysis.syntax_error:
        return GradeReport(
            Verdict.COMPILE_ERROR, 0, total, analysis=analysis.to_dict(),
            message=analysis.syntax_error,
        )  # fmt: skip
    problems = violations(analysis, policy)
    if problems:
        return GradeReport(
            Verdict.REJECTED, 0, total, analysis=analysis.to_dict(), message="; ".join(problems)
        )

    sem = asyncio.Semaphore(case_concurrency)
    results: list[CaseResult | None] = [None] * total

    async def one(index: int, case: TestCase) -> None:
        async with sem:
            results[index] = await _run_case(
                sandbox, request.code, case, request.limits, comparator
            )

    try:
        async with asyncio.TaskGroup() as tg:
            for i, case in enumerate(request.tests):
                tg.create_task(one(i, case))
    except* SandboxError as group:
        raise group.exceptions[0] from None

    cases = [r for r in results if r is not None]
    passed = sum(r.verdict is Verdict.ACCEPTED for r in cases)
    overall = next((r.verdict for r in cases if r.verdict is not Verdict.ACCEPTED), Verdict.ACCEPTED)
    return GradeReport(overall, passed, total, cases, analysis.to_dict())

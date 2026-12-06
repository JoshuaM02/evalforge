"""EvalForge: safe, scalable evaluation of untrusted Python code."""

from evalforge.grader import grade
from evalforge.models import (
    CaseResult,
    GradeReport,
    Limits,
    Status,
    SubmissionRecord,
    SubmissionRequest,
    TestCase,
    Verdict,
)

__all__ = [
    "CaseResult",
    "GradeReport",
    "Limits",
    "Status",
    "SubmissionRecord",
    "SubmissionRequest",
    "TestCase",
    "Verdict",
    "grade",
]
__version__ = "1.0.0"

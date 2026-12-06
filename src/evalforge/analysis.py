"""Static triage of submitted code using only the stdlib `ast` module.

This is a *signal*, never a security boundary: Python is too dynamic to be
sandboxed by inspection. Real isolation lives in `evalforge.sandbox`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BANNED_IMPORTS = frozenset(
    {
        "subprocess", "socket", "ssl", "ctypes", "multiprocessing", "pty", "ftplib",
        "smtplib", "telnetlib", "http", "urllib", "requests", "httpx", "asyncio.subprocess",
    }
)  # fmt: skip
_RISKY_NAMES = frozenset({"eval", "exec", "compile", "__import__"})
_RISKY_ATTRS = {
    "os": frozenset({"system", "popen", "fork", "kill", "execv", "execve", "spawnl", "spawnv"}),
    "importlib": frozenset({"import_module"}),
}


@dataclass(slots=True)
class AnalysisReport:
    syntax_error: str | None = None
    complexity: dict[str, int] = field(default_factory=dict)
    imports: list[str] = field(default_factory=list)
    risky_calls: list[dict[str, Any]] = field(default_factory=list)
    loc: int = 0

    @property
    def max_complexity(self) -> int:
        return max(self.complexity.values(), default=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "syntax_error": self.syntax_error,
            "complexity": self.complexity,
            "max_complexity": self.max_complexity,
            "imports": self.imports,
            "risky_calls": self.risky_calls,
            "loc": self.loc,
        }


@dataclass(frozen=True, slots=True)
class Policy:
    banned_imports: frozenset[str] = DEFAULT_BANNED_IMPORTS
    reject_risky_calls: bool = False
    max_complexity: int | None = None


def _node_cost(node: ast.AST) -> int:
    if isinstance(
        node,
        ast.If | ast.For | ast.AsyncFor | ast.While | ast.ExceptHandler | ast.IfExp | ast.match_case,
    ):
        return 1
    if isinstance(node, ast.BoolOp):
        return len(node.values) - 1
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    return 0


def _cyclomatic(body: list[ast.stmt]) -> int:
    """McCabe complexity of a statement list, not descending into nested scopes."""
    total = 1
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            continue
        total += _node_cost(node)
        stack.extend(ast.iter_child_nodes(node))
    return total


class _Collector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scope: list[str] = []
        self.complexity: dict[str, int] = {}
        self.imports: set[str] = set()
        self.risky: list[dict[str, Any]] = []

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        qual = ".".join([*self.scope, node.name])
        self.complexity[qual] = _cyclomatic(node.body)
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.update(alias.name for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0 and node.module:
            self.imports.add(node.module)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name) and func.id in _RISKY_NAMES:
            self.risky.append({"line": node.lineno, "call": func.id})
        elif (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.attr in _RISKY_ATTRS.get(func.value.id, frozenset())
        ):
            self.risky.append({"line": node.lineno, "call": f"{func.value.id}.{func.attr}"})
        self.generic_visit(node)


def analyze(code: str) -> AnalysisReport:
    report = AnalysisReport(loc=sum(1 for ln in code.splitlines() if ln.strip()))
    try:
        tree = ast.parse(code)
        collector = _Collector()
        collector.visit(tree)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        report.syntax_error = f"{type(exc).__name__}: {exc}"
        return report
    report.complexity = {"<module>": _cyclomatic(tree.body), **collector.complexity}
    report.imports = sorted(collector.imports)
    report.risky_calls = collector.risky
    return report


def violations(report: AnalysisReport, policy: Policy) -> list[str]:
    """Human-readable policy violations; empty list means the code may run."""
    found: list[str] = []
    for name in report.imports:
        root = name.split(".")[0]
        if name in policy.banned_imports or root in policy.banned_imports:
            found.append(f"import of {name!r} is not allowed")
    if policy.reject_risky_calls:
        found.extend(f"call to {c['call']}() on line {c['line']}" for c in report.risky_calls)
    if policy.max_complexity is not None and report.max_complexity > policy.max_complexity:
        found.append(
            f"cyclomatic complexity {report.max_complexity} exceeds limit {policy.max_complexity}"
        )
    return found

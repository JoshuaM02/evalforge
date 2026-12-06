"""Command line: `evalforge grade SOLUTION TESTS.json` and `evalforge serve`."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from evalforge.bootstrap import build_sandbox
from evalforge.comparators import available
from evalforge.config import Settings
from evalforge.grader import grade
from evalforge.models import Limits, SubmissionRequest, TestCase, Verdict


def _load_request(solution: Path, tests_file: Path, comparator: str | None) -> SubmissionRequest:
    spec = json.loads(tests_file.read_text(encoding="utf-8"))
    return SubmissionRequest(
        code=solution.read_text(encoding="utf-8"),
        tests=tuple(TestCase.from_dict(t) for t in spec["tests"]),
        limits=Limits.from_dict(spec.get("limits", {})),
        comparator=comparator or spec.get("comparator", "tokens"),
    )


def _cmd_grade(args: argparse.Namespace) -> int:
    settings = Settings(sandbox=args.sandbox)
    request = _load_request(args.solution, args.tests, args.comparator)
    report = asyncio.run(grade(build_sandbox(settings), request))
    print(json.dumps(report.to_dict(), indent=2))
    return 0 if report.verdict is Verdict.ACCEPTED else 1


def _cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print("Install the API extra first: pip install 'evalforge[api]'", file=sys.stderr)
        return 2
    uvicorn.run(
        "evalforge.api:create_app", factory=True, host=args.host, port=args.port, reload=args.reload
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalforge", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser("grade", help="grade one solution file against a tests JSON file")
    g.add_argument("solution", type=Path)
    g.add_argument("tests", type=Path)
    g.add_argument("--sandbox", choices=["subprocess", "docker"], default="subprocess")
    g.add_argument("--comparator", choices=available(), default=None)
    g.set_defaults(func=_cmd_grade)

    s = sub.add_parser("serve", help="run the HTTP API (needs the `api` extra)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=_cmd_serve)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

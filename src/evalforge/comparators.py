"""Output comparators. Pick the strictest one that is fair for the problem."""

from __future__ import annotations

import math
from collections.abc import Callable

Comparator = Callable[[str, str], bool]


def exact(expected: str, actual: str) -> bool:
    return expected == actual


def lines(expected: str, actual: str) -> bool:
    """Ignore trailing whitespace on each line and trailing blank lines."""

    def norm(s: str) -> list[str]:
        return [ln.rstrip() for ln in s.rstrip().splitlines()]

    return norm(expected) == norm(actual)


def _token_equal(a: str, b: str, rel: float, abs_: float) -> bool:
    if a == b:
        return True
    try:
        fa, fb = float(a), float(b)
    except ValueError:
        return False
    if math.isnan(fa) or math.isnan(fb):
        return False
    return math.isclose(fa, fb, rel_tol=rel, abs_tol=abs_)


def make_token_comparator(rel: float = 0.0, abs_: float = 0.0) -> Comparator:
    def compare(expected: str, actual: str) -> bool:
        e, a = expected.split(), actual.split()
        return len(e) == len(a) and all(_token_equal(x, y, rel, abs_) for x, y in zip(e, a))

    return compare


tokens: Comparator = make_token_comparator()
floats: Comparator = make_token_comparator(rel=1e-6, abs_=1e-9)

_REGISTRY: dict[str, Comparator] = {
    "exact": exact,
    "lines": lines,
    "tokens": tokens,
    "float": floats,
}


def get_comparator(name: str) -> Comparator:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(f"unknown comparator {name!r}; choose from {sorted(_REGISTRY)}") from None


def available() -> list[str]:
    return sorted(_REGISTRY)

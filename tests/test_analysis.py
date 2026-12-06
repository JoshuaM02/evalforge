from evalforge.analysis import Policy, analyze, violations

SAMPLE = '''
import os, sys
from subprocess import run

def simple(x):
    return x

def branchy(xs):
    total = 0
    for x in xs:            # +1
        if x > 0 and x < 9:  # +1 (if) +1 (and)
            total += x
    return total

class K:
    def method(self):
        def inner():
            return [i for i in range(3) if i]   # +1 comprehension, +1 if
        return inner()
'''


def test_cyclomatic_complexity_per_scope():
    r = analyze(SAMPLE)
    assert r.complexity["simple"] == 1
    assert r.complexity["branchy"] == 4
    assert r.complexity["K.method"] == 1          # nested def is counted separately
    assert r.complexity["K.method.inner"] == 3
    assert r.max_complexity == 4


def test_syntax_error_is_reported_not_raised():
    r = analyze("def broken(:\n")
    assert r.syntax_error and "SyntaxError" in r.syntax_error


def test_banned_imports_cover_submodules_and_from_imports():
    r = analyze("import subprocess\nfrom urllib.request import urlopen\nimport math")
    found = violations(r, Policy())
    assert any("subprocess" in v for v in found)
    assert any("urllib.request" in v for v in found)
    assert not any("math" in v for v in found)


def test_risky_calls_detected_and_optionally_rejected():
    r = analyze("import os\neval('1')\nos.system('ls')")
    assert {c["call"] for c in r.risky_calls} == {"eval", "os.system"}
    assert violations(r, Policy()) == []
    assert len(violations(r, Policy(reject_risky_calls=True))) == 2


def test_complexity_limit():
    r = analyze(SAMPLE)
    assert violations(r, Policy(banned_imports=frozenset(), max_complexity=3))
    assert not violations(r, Policy(banned_imports=frozenset(), max_complexity=4))

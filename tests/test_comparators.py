import pytest

from evalforge.comparators import exact, floats, get_comparator, lines, tokens


def test_exact_is_strict():
    assert exact("a\n", "a\n")
    assert not exact("a\n", "a")


def test_lines_ignores_trailing_space_and_blank_tail():
    assert lines("a  \nb\n\n", "a\nb")
    assert not lines("a\nb", "a\nc")


def test_tokens_ignore_layout():
    assert tokens("1 2 3", "1\n2\t3\n\n")
    assert not tokens("1 2", "1 2 3")


def test_tokens_are_strict_about_numbers():
    assert not tokens("0.3", "0.30000001")


def test_floats_allow_tolerance_but_not_nan():
    assert floats("0.3", "0.30000001")
    assert not floats("1.0", "1.1")
    assert not floats("nan", "1")


def test_registry_rejects_unknown_names():
    with pytest.raises(ValueError):
        get_comparator("fuzzy")

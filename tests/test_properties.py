import pytest

pytest.importorskip("hypothesis")
from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from evalforge.comparators import tokens  # noqa: E402

words = st.lists(st.text(alphabet="abc123.-", min_size=1, max_size=6), min_size=1, max_size=20)


@given(words)
def test_token_comparison_ignores_whitespace_layout(ws):
    assert tokens(" ".join(ws), "\n".join(ws) + "\n\n")


@given(words, words)
def test_token_comparison_is_symmetric(a, b):
    left, right = " ".join(a), " ".join(b)
    assert tokens(left, right) == tokens(right, left)

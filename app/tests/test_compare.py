"""Output comparison modes (judge/compare.py)."""
import pytest

from judge.compare import EXACT, FLOAT_TOLERANCE, IGNORE_TRAILING_WHITESPACE, TOKEN, compare


class TestExact:
    def test_identical(self):
        assert compare("42\n", "42\n", EXACT)

    def test_trailing_newline_matters(self):
        assert not compare("42", "42\n", EXACT)

    def test_trailing_space_matters(self):
        assert not compare("42 \n", "42\n", EXACT)

    def test_windows_line_endings_are_normalised(self):
        assert compare("a\r\nb\r\n", "a\nb\n", EXACT)


class TestIgnoreTrailingWhitespace:
    @pytest.mark.parametrize("actual", ["42", "42\n", "42\n\n\n", "42   \n", "42\t\n"])
    def test_accepts_trailing_whitespace(self, actual):
        assert compare(actual, "42\n", IGNORE_TRAILING_WHITESPACE)

    def test_default_mode_is_this_one(self):
        assert compare("42  \n\n", "42")

    def test_leading_whitespace_matters(self):
        assert not compare(" 42", "42", IGNORE_TRAILING_WHITESPACE)

    def test_inner_blank_line_matters(self):
        assert not compare("a\n\nb", "a\nb", IGNORE_TRAILING_WHITESPACE)

    def test_different_text(self):
        assert not compare("43", "42", IGNORE_TRAILING_WHITESPACE)

    def test_empty_outputs_match(self):
        assert compare("", "\n", IGNORE_TRAILING_WHITESPACE)


class TestToken:
    def test_ignores_layout(self):
        assert compare("1   2\n3", "1 2 3", TOKEN)

    def test_different_order_fails(self):
        assert not compare("2 1", "1 2", TOKEN)

    def test_different_length_fails(self):
        assert not compare("1 2", "1 2 3", TOKEN)


class TestFloatTolerance:
    def test_within_tolerance(self):
        assert compare("3.1415927", "3.1415926", FLOAT_TOLERANCE, tolerance=1e-6)

    def test_outside_tolerance(self):
        assert not compare("3.15", "3.14", FLOAT_TOLERANCE, tolerance=1e-6)

    def test_relative_tolerance_for_big_numbers(self):
        assert compare("1000000.5", "1000000.0", FLOAT_TOLERANCE, tolerance=1e-6)

    def test_words_must_match_exactly(self):
        assert compare("YES 1.0000001", "YES 1.0", FLOAT_TOLERANCE, tolerance=1e-6)
        assert not compare("NO 1.0", "YES 1.0", FLOAT_TOLERANCE, tolerance=1e-6)

    def test_nan_and_inf_must_match_exactly(self):
        assert compare("nan", "nan", FLOAT_TOLERANCE)
        assert not compare("inf", "1e300", FLOAT_TOLERANCE)

    def test_token_count_must_match(self):
        assert not compare("1.0", "1.0 2.0", FLOAT_TOLERANCE)


def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        compare("a", "a", "no-such-mode")

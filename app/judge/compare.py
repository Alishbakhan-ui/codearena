"""
Comparing a program's output with the expected output.

Pure functions with no Django imports, so they are easy to unit test.
This runs in the Celery worker, OUTSIDE the sandbox: the expected output
never goes into a sandbox container.
"""
import math

EXACT = "exact"
IGNORE_TRAILING_WHITESPACE = "ignore_trailing_whitespace"
TOKEN = "token"
FLOAT_TOLERANCE = "float_tolerance"


def normalize_newlines(text):
    """Windows (\\r\\n) and old Mac (\\r) line endings become \\n."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compare(actual, expected, mode=IGNORE_TRAILING_WHITESPACE, tolerance=1e-6):
    """Return True if `actual` is an acceptable answer for `expected`."""
    actual = normalize_newlines(actual)
    expected = normalize_newlines(expected)

    if mode == EXACT:
        return actual == expected
    if mode == IGNORE_TRAILING_WHITESPACE:
        return _without_trailing_whitespace(actual) == _without_trailing_whitespace(expected)
    if mode == TOKEN:
        return actual.split() == expected.split()
    if mode == FLOAT_TOLERANCE:
        return _tokens_match_with_tolerance(actual.split(), expected.split(), tolerance)
    raise ValueError(f"Unknown comparison mode: {mode!r}")


def _without_trailing_whitespace(text):
    """Lines with trailing spaces/tabs removed, and no blank lines at the end."""
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def _to_number(token):
    """The token as a finite float, or None if it is not a number."""
    try:
        value = float(token)
    except ValueError:
        return None
    # "nan" and "inf" are accepted by float() but cannot be compared with a
    # tolerance, so such tokens must match exactly instead.
    return value if math.isfinite(value) else None


def _tokens_match_with_tolerance(actual_tokens, expected_tokens, tolerance):
    """
    Token by token. Numbers may differ by at most `tolerance` (absolute
    difference for numbers up to 1, relative difference for bigger numbers);
    every other token must match exactly.
    """
    if len(actual_tokens) != len(expected_tokens):
        return False
    for actual, expected in zip(actual_tokens, expected_tokens):
        if actual == expected:
            continue
        actual_number = _to_number(actual)
        expected_number = _to_number(expected)
        if actual_number is None or expected_number is None:
            return False
        if abs(actual_number - expected_number) > tolerance * max(1.0, abs(expected_number)):
            return False
    return True

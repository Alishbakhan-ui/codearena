"""Scoring: partial and all-or-nothing (judge/scoring.py)."""
from judge.scoring import ALL_OR_NOTHING, PARTIAL, ScoredTest, calculate_test_score


def scored(*passed, weight=1, hidden=True):
    return [ScoredTest(weight=weight, is_hidden=hidden, passed=p) for p in passed]


def test_partial_all_passed():
    assert calculate_test_score(scored(True, True, True, True), 100, PARTIAL) == 100.0


def test_partial_half_passed():
    assert calculate_test_score(scored(True, False, True, False), 100, PARTIAL) == 50.0


def test_partial_none_passed():
    assert calculate_test_score(scored(False, False), 100, PARTIAL) == 0.0


def test_partial_uses_weights():
    cases = [ScoredTest(3, True, True), ScoredTest(1, True, False)]
    assert calculate_test_score(cases, 100, PARTIAL) == 75.0


def test_partial_scales_with_marks():
    assert calculate_test_score(scored(True, False), 40, PARTIAL) == 20.0


def test_partial_rounds_to_two_decimals():
    assert calculate_test_score(scored(True, False, False), 100, PARTIAL) == 33.33


def test_all_or_nothing_full_marks_when_everything_passes():
    assert calculate_test_score(scored(True, True, True), 100, ALL_OR_NOTHING) == 100.0


def test_all_or_nothing_zero_when_one_fails():
    assert calculate_test_score(scored(True, True, False), 100, ALL_OR_NOTHING) == 0.0


def test_not_run_tests_count_as_failed():
    # stop_on_first_fail: tests that did not run are passed=False.
    assert calculate_test_score(scored(True, False, False, False), 100, ALL_OR_NOTHING) == 0.0


def test_public_tests_excluded_when_they_do_not_count():
    cases = [ScoredTest(1, False, False), ScoredTest(1, True, True)]
    assert calculate_test_score(cases, 100, PARTIAL, public_tests_count=False) == 100.0


def test_public_tests_included_when_they_count():
    cases = [ScoredTest(1, False, False), ScoredTest(1, True, True)]
    assert calculate_test_score(cases, 100, PARTIAL, public_tests_count=True) == 50.0


def test_no_counted_tests_gives_zero():
    assert calculate_test_score([], 100, PARTIAL) == 0.0
    only_public = [ScoredTest(1, False, True)]
    assert calculate_test_score(only_public, 100, PARTIAL, public_tests_count=False) == 0.0

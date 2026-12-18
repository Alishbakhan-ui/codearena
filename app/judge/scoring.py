"""
Turning test case results into a score. Pure functions, no Django imports.
"""
from dataclasses import dataclass

PARTIAL = "partial"
ALL_OR_NOTHING = "all_or_nothing"


@dataclass(frozen=True)
class ScoredTest:
    weight: int
    is_hidden: bool
    passed: bool  # False also for test cases that were not run (stop on first fail).


def counted_tests(tests, public_tests_count=True):
    """The tests that count toward the score. Public ones count only if the problem says so."""
    return [test for test in tests if test.is_hidden or public_tests_count]


def calculate_test_score(tests, marks, scoring_mode=PARTIAL, public_tests_count=True):
    """
    partial:        passed weight / total weight * marks
    all_or_nothing: full marks only if every counted test passed, else 0
    Returns 0.0 if no test counts.

    (Not named "test_score": pytest would mistake an imported test_... function for a test.)
    """
    counted = counted_tests(tests, public_tests_count)
    total_weight = sum(test.weight for test in counted)
    if total_weight == 0:
        return 0.0
    passed_weight = sum(test.weight for test in counted if test.passed)

    if scoring_mode == ALL_OR_NOTHING:
        return float(marks) if passed_weight == total_weight else 0.0
    return round(passed_weight / total_weight * marks, 2)

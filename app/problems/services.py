"""Actions on problems that are more than a simple form save."""
from django.db import transaction
from django.db.models import Max

from .models import Problem, TestCase


def run_reference_check(problem):
    """
    Check that the reference solution passes every test case.

    TODO (code runner task): replace this placeholder. The real version must
    run problem.reference_solution against every test case in the sandbox
    (using the problem's time and memory limits and comparison mode), then
    set reference_check_status to "passed" or "failed", store a per-test
    report in reference_check_report and set reference_checked_at.

    For now it does NOT pretend to run anything: it leaves the status as
    "not_checked" and stores a message saying the runner is not available.
    """
    problem.reference_check_status = Problem.ReferenceCheckStatus.NOT_CHECKED
    problem.reference_check_report = {"message": "Code runner not available yet"}
    problem.reference_checked_at = None
    problem.save(update_fields=["reference_check_status", "reference_check_report", "reference_checked_at"])
    return problem.reference_check_report["message"]


def mark_reference_check_outdated(problem):
    """
    Call this after the test cases, reference solution or judging settings
    change. An old "passed" result no longer proves anything, so the check
    must be run again (and passed) before the problem can be published.
    Returns True if a previous result was cleared.
    """
    if problem.reference_check_status == Problem.ReferenceCheckStatus.NOT_CHECKED:
        return False
    problem.reference_check_status = Problem.ReferenceCheckStatus.NOT_CHECKED
    problem.reference_check_report = {
        "message": "Test cases, reference solution or judging settings changed. Run the reference check again."
    }
    problem.reference_checked_at = None
    problem.save(update_fields=["reference_check_status", "reference_check_report", "reference_checked_at"])
    return True


def next_test_case_order(problem):
    highest = problem.test_cases.aggregate(highest=Max("order"))["highest"]
    return (highest or 0) + 1


@transaction.atomic
def add_test_cases(problem, cases, replace_existing=False):
    """Save test cases from a JSON upload: all of them, or none if anything fails."""
    if replace_existing:
        problem.test_cases.all().delete()
    first_order = next_test_case_order(problem)
    TestCase.objects.bulk_create(
        TestCase(problem=problem, order=first_order + index, **case) for index, case in enumerate(cases)
    )
    # The caller must then call mark_reference_check_outdated(problem).

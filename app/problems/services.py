"""Actions on problems that are more than a simple form save."""
import logging
import uuid

from django.db import transaction
from django.db.models import Max

from .models import Problem, TestCase

logger = logging.getLogger(__name__)


REFERENCE_CHECK_FIELDS = ["reference_check_status", "reference_check_report", "reference_checked_at"]


def run_reference_check(problem):
    """
    Start checking that the reference solution passes every test case.

    The real work happens in the Celery task judge.tasks.run_reference_check_task,
    so the web request returns at once. That task runs the reference solution
    in the sandbox against ALL test cases and sets the status to "passed"
    (all Accepted) or "failed".

    Each check gets a run_id, stored in the report while it runs. If the test
    cases or solution change meanwhile, the report is replaced (see
    mark_reference_check_outdated) and the task drops its outdated result.
    Returns a message for the teacher.
    """
    if not hasattr(problem, "reference_solution"):
        return "Add a reference solution first."
    if not problem.test_cases.exists():
        return "Add test cases first."
    from core.platform import is_language_enabled, language_disabled_message

    if not is_language_enabled(problem.reference_solution.language):
        return language_disabled_message(problem.reference_solution.language)

    # Imported here because judge.tasks imports problems.models (avoids a circular import).
    from judge.tasks import run_reference_check_task

    run_id = uuid.uuid4().hex
    problem.reference_check_status = Problem.ReferenceCheckStatus.NOT_CHECKED
    problem.reference_check_report = {"run_id": run_id, "message": "The reference check is running..."}
    problem.reference_checked_at = None
    problem.save(update_fields=REFERENCE_CHECK_FIELDS)

    try:
        run_reference_check_task.delay(problem.pk, run_id)
    except Exception:
        logger.exception("Could not queue the reference check of problem %s", problem.pk)
        problem.reference_check_report = {"message": "Could not start the check: the job queue is not available."}
        problem.save(update_fields=REFERENCE_CHECK_FIELDS)
        return problem.reference_check_report["message"]
    return "started. This page refreshes until it has finished."


def mark_reference_check_outdated(problem):
    """
    Call this after the test cases, reference solution or judging settings
    change. An old "passed" result no longer proves anything, so the check
    must be run again (and passed) before the problem can be published.
    A check that is still running is cancelled the same way: its run_id
    disappears from the report, so its result will be dropped.
    Returns True if a previous result (or running check) was cleared.
    """
    running = "run_id" in problem.reference_check_report
    if problem.reference_check_status == Problem.ReferenceCheckStatus.NOT_CHECKED and not running:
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

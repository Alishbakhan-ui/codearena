"""
Celery tasks of the judge. They run in the worker, the only service that can
reach Docker.

Retries: if Docker or the database fails (RunnerError / OperationalError),
Celery retries the task up to 3 times, waiting 5, 10 and 20 seconds. When
the last try also fails, on_failure() reports an Internal Error. The student
is never blamed for it.
"""
import logging

import docker
from celery import Task, shared_task
from docker.errors import ImageNotFound
from celery.signals import worker_ready
from django.db import OperationalError, transaction
from django.db.models import F
from django.utils import timezone

from problems.models import Problem

from .constants import Verdict
from .formatting import format_memory
from .judging import evaluate_code, overall_verdict
from .models import Submission, TestResult
from .runner import GCC_IMAGE, PYTHON_IMAGE, RunnerError, cleanup_leftover_sandboxes
from .scoring import PARTIAL, ScoredTest, calculate_test_score

logger = logging.getLogger(__name__)

RETRY_OPTIONS = {
    # acks_late: the task is removed from the queue only after it finished,
    # so a worker crash in the middle does not lose it.
    "acks_late": True,
    "autoretry_for": (RunnerError, OperationalError),
    "max_retries": 3,
    "retry_backoff": 5,  # Wait 5 s, then 10 s, then 20 s.
    "retry_backoff_max": 60,
    "retry_jitter": False,
    # Stop a judging task that takes too long. The hard limit (9 min) is
    # shorter than STUCK_AFTER_MINUTES (10), so requeue_stuck never starts a
    # second copy of a task that is still working.
    "soft_time_limit": 8 * 60,
    "time_limit": 9 * 60,
}


# --- Judging a submission ----------------------------------------------------------

class SubmissionTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Called once all retries have failed (or for an unexpected error)."""
        submission_id = args[0] if args else kwargs.get("submission_id")
        logger.error("Submission %s: internal error: %s", submission_id, exc)
        Submission.objects.filter(
            pk=submission_id, status__in=[Submission.Status.QUEUED, Submission.Status.RUNNING]
        ).update(status=Submission.Status.INTERNAL_ERROR, verdict=Verdict.INTERNAL_ERROR, finished_at=timezone.now())


@shared_task(bind=True, base=SubmissionTask, **RETRY_OPTIONS)
def judge_submission(self, submission_id):
    """queued -> running -> finished. Saves a TestResult for every test case that ran."""
    # Claim the submission. Only a queued one can be started (a retry may also
    # continue a running one). The UPDATE is atomic, so if the same submission
    # is in the queue twice, only one copy judges it.
    allowed = [Submission.Status.QUEUED]
    if self.request.retries > 0:
        allowed.append(Submission.Status.RUNNING)
    claimed = Submission.objects.filter(pk=submission_id, status__in=allowed).update(
        status=Submission.Status.RUNNING, started_at=timezone.now(), attempts=F("attempts") + 1
    )
    if not claimed:
        logger.info("Submission %s is not waiting to be judged; skipping.", submission_id)
        return

    submission = Submission.objects.select_related("problem", "exam").get(pk=submission_id)
    problem = submission.problem

    test_cases = list(problem.test_cases.all())
    custom_input = None
    if submission.kind == Submission.Kind.RUN:
        # A run uses only the public test cases, plus the custom input if given.
        test_cases = [test_case for test_case in test_cases if not test_case.is_hidden]
        custom_input = submission.custom_input or None

    evaluation = evaluate_code(
        submission.language,
        submission.code,
        problem,
        test_cases,
        custom_input=custom_input,
        stop_on_first_fail=problem.stop_on_first_fail,
    )
    _save_evaluation(submission, test_cases, evaluation)


def _save_evaluation(submission, test_cases, evaluation):
    problem = submission.problem
    case_results = [result for result in evaluation.results if not result.is_custom_input]
    passed_ids = {result.test_case.pk for result in case_results if result.verdict == Verdict.ACCEPTED}

    submission.total_count = len(test_cases)  # Includes test cases skipped by "stop on first fail".
    submission.passed_count = len(passed_ids)
    submission.compile_output = evaluation.compile_output.replace("\x00", "�")
    submission.max_time_ms = max((result.time_ms for result in evaluation.results), default=0)
    submission.max_memory_kb = max((result.memory_kb for result in evaluation.results), default=0)
    if evaluation.compiled:
        submission.verdict = overall_verdict(evaluation.results)
    else:
        submission.verdict = Verdict.COMPILATION_ERROR

    if submission.kind == Submission.Kind.SUBMIT:
        scoring_mode = submission.exam.scoring_mode if submission.exam else PARTIAL
        scored = [ScoredTest(test.weight, test.is_hidden, test.pk in passed_ids) for test in test_cases]
        submission.test_score = calculate_test_score(scored, problem.marks, scoring_mode, problem.public_tests_count)

    submission.status = Submission.Status.FINISHED
    submission.finished_at = timezone.now()

    with transaction.atomic():
        submission.results.all().delete()  # From an earlier, failed try.
        TestResult.objects.bulk_create(
            TestResult(
                submission=submission,
                test_case=result.test_case,
                is_custom_input=result.is_custom_input,
                is_hidden=bool(result.test_case and result.test_case.is_hidden),
                verdict=result.verdict,
                time_ms=result.time_ms,
                memory_kb=result.memory_kb,
                exit_code=result.exit_code,
                actual_output=result.output,
                stderr=result.stderr,
            )
            for result in evaluation.results
        )
        submission.save()

    # The test score is saved. Only now the AI judge (Task 6) gets the Submit.
    if submission.kind == Submission.Kind.SUBMIT:
        _start_ai_review(submission)


def _start_ai_review(submission):
    """Start the AI review. Never raises: the AI can never block or break judging."""
    try:
        from .ai_review import after_judging

        after_judging(submission)
    except Exception:
        logger.exception("Submission %s: could not start the AI review", submission.pk)


# --- Reference check -----------------------------------------------------------------

def _finish_reference_check(problem_id, run_id, status, report, checked):
    """
    Save the result, but only if this run is still the current one. If the
    teacher changed the test cases or the solution while it was running,
    the report no longer holds our run_id and this outdated result is dropped.
    """
    with transaction.atomic():
        problem = Problem.objects.select_for_update().get(pk=problem_id)
        if problem.reference_check_report.get("run_id") != run_id:
            return False
        problem.reference_check_status = status
        problem.reference_check_report = report
        problem.reference_checked_at = timezone.now() if checked else None
        problem.save(update_fields=["reference_check_status", "reference_check_report", "reference_checked_at"])
        return True


class ReferenceCheckTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        problem_id, run_id = args
        logger.error("Reference check of problem %s: internal error: %s", problem_id, exc)
        _finish_reference_check(
            problem_id,
            run_id,
            Problem.ReferenceCheckStatus.NOT_CHECKED,
            {"message": "Internal error: the reference check could not run. Please try again later."},
            checked=False,
        )


@shared_task(bind=True, base=ReferenceCheckTask, **RETRY_OPTIONS)
def run_reference_check_task(self, problem_id, run_id):
    """Run the reference solution against ALL test cases. All Accepted -> "passed"."""
    problem = Problem.objects.get(pk=problem_id)
    if problem.reference_check_report.get("run_id") != run_id:
        return  # Already outdated.

    reference = getattr(problem, "reference_solution", None)
    test_cases = list(problem.test_cases.all())
    if reference is None or not test_cases:
        _finish_reference_check(
            problem_id, run_id, Problem.ReferenceCheckStatus.NOT_CHECKED,
            {"message": "A reference solution and at least one test case are needed."}, checked=False,
        )
        return

    evaluation = evaluate_code(reference.language, reference.code, problem, test_cases)

    if not evaluation.compiled:
        status = Problem.ReferenceCheckStatus.FAILED
        report = {"message": "The reference solution does not compile.", "compile_output": evaluation.compile_output}
    else:
        # Only verdicts, times and memory: no inputs or outputs go into the report.
        tests = [
            {
                "order": result.test_case.order,
                "hidden": result.test_case.is_hidden,
                "verdict": result.verdict,
                "time_ms": result.time_ms,
                "memory_kb": result.memory_kb,
            }
            for result in evaluation.results
        ]
        failed = sum(1 for test in tests if test["verdict"] != Verdict.ACCEPTED)
        status = Problem.ReferenceCheckStatus.FAILED if failed else Problem.ReferenceCheckStatus.PASSED
        message = (
            f"{failed} of {len(tests)} test cases did not pass." if failed
            else f"All {len(tests)} test cases passed."
        )
        slowest = max(test["time_ms"] for test in tests)
        peak_kb = max(test["memory_kb"] for test in tests)
        memory_note = (
            f" Peak memory: {format_memory(peak_kb)} (limit {problem.memory_limit_mb} MB)." if peak_kb else ""
        )
        report = {
            "message": f"{message} Slowest: {slowest} ms (limit {problem.time_limit_ms} ms).{memory_note}",
            "tests": tests,
        }

    _finish_reference_check(problem_id, run_id, status, report, checked=True)


# --- AI judge (Task 6, judge/ai_review.py) ---------------------------------------------

class AIReviewTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """An unexpected error or a time limit: the review is "failed"; the test score is untouched."""
        from .ai_review import ERROR_INTERNAL, finish_review
        from .models import AIReview

        submission_id = args[0] if args else kwargs.get("submission_id")
        run_id = args[1] if len(args) > 1 else kwargs.get("run_id")
        logger.error("AI review of submission %s failed: %s", submission_id, type(exc).__name__)
        finish_review(submission_id, run_id, AIReview.Status.FAILED, error_message=ERROR_INTERNAL)


@shared_task(bind=True, base=AIReviewTask, acks_late=True, max_retries=2, soft_time_limit=3 * 60, time_limit=4 * 60)
def ai_review_submission(self, submission_id, run_id):
    """Ask the AI judge about one judged Submit. Network errors and timeouts: 2 retries (10 s, 20 s)."""
    from .ai_review import AI_RETRY_BACKOFF_SECONDS, RETRY, run_ai_review_job

    if run_ai_review_job(submission_id, run_id, retries_done=self.request.retries) == RETRY:
        raise self.retry(countdown=AI_RETRY_BACKOFF_SECONDS * 2 ** self.request.retries)


class AITestCaseTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        from .ai_testcases import ERROR_RUNNER, finish_failed

        request_id = args[0] if args else kwargs.get("request_id")
        logger.error("AI test case request %s failed: %s", request_id, type(exc).__name__)
        finish_failed(request_id, ERROR_RUNNER)


@shared_task(bind=True, base=AITestCaseTask, **RETRY_OPTIONS)
def suggest_test_cases_task(self, request_id):
    """AI test case helper: AI inputs, then the reference solution's outputs (judge/ai_testcases.py)."""
    from .ai_review import AI_RETRY_BACKOFF_SECONDS, RETRY
    from .ai_testcases import run_suggestions_job

    if run_suggestions_job(request_id, retries_done=self.request.retries) == RETRY:
        raise self.retry(countdown=AI_RETRY_BACKOFF_SECONDS * 2 ** self.request.retries)


# --- Worker start ------------------------------------------------------------------

@worker_ready.connect
def _cleanup_sandboxes_on_start(**kwargs):
    """
    Safety net, once when the worker starts: remove sandbox containers and
    volumes left behind by an earlier worker (crash, restart, hung Docker call).
    """
    try:
        containers, volumes = cleanup_leftover_sandboxes()
        logger.info("Worker start: removed %d leftover sandbox container(s) and %d volume(s).", containers, volumes)
    except Exception:  # Never stop the worker from starting.
        logger.exception("Worker start: sandbox cleanup failed")


# --- Health ------------------------------------------------------------------------

@shared_task
def ping_docker():
    """Used by /health: can the worker reach the Docker daemon? Returns True or False."""
    try:
        client = docker.from_env(timeout=2)
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception as error:
        logger.warning("Docker ping failed: %s", error)
        return False


@shared_task
def check_runner_images():
    """Used by /manage/settings/: are the runner images built? Returns {image name: True/False}."""
    found = {}
    try:
        client = docker.from_env(timeout=2)
        try:
            for image in (PYTHON_IMAGE, GCC_IMAGE):
                try:
                    client.images.get(image)
                    found[image] = True
                except ImageNotFound:
                    found[image] = False
        finally:
            client.close()
    except Exception as error:
        logger.warning("Runner image check failed: %s", error)
        return {}
    return found

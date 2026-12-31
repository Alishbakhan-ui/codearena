"""
Rejudging: put an existing submission through the judge again, with the
same code and the same language (task 5B). Teachers rejudge after fixing a
test case or after an Internal Error.

- The earlier result is kept in SubmissionJudgeHistory first.
- A submission that is queued or running is NEVER rejudged (it is skipped),
  so one submission is never judged twice at the same time.
- Only "Submit"s are rejudged: runs are never scored.
"""
from django.db import transaction
from django.utils import timezone

from core.audit import record
from core.models import AuditLog

from .models import Submission, SubmissionJudgeHistory
from .services import IN_PROGRESS, queue_submission


def rejudge_submission(submission_id, actor=None, log=True):
    """
    Reset one submission and put it back in the judging queue.
    Returns True if it was queued, False if it is queued or running right now
    (or is not a Submit). log=False: the caller writes one audit entry for many.
    """
    with transaction.atomic():
        # The row lock makes the "not in progress" check and the reset one step.
        submission = Submission.objects.select_for_update().get(pk=submission_id)
        if submission.status in IN_PROGRESS or submission.kind != Submission.Kind.SUBMIT:
            return False

        SubmissionJudgeHistory.objects.create(
            submission=submission,
            verdict=submission.verdict,
            test_score=submission.test_score,
            judged_at=submission.finished_at or timezone.now(),
        )
        submission.results.all().delete()  # The worker writes new ones.
        Submission.objects.filter(pk=submission.pk).update(
            status=Submission.Status.QUEUED,
            verdict="",
            passed_count=0,
            total_count=0,
            max_time_ms=0,
            max_memory_kb=0,
            compile_output="",
            test_score=None,
            final_score=None,
            attempts=0,
            started_at=None,
            finished_at=None,
        )
        if log:
            record(actor, AuditLog.Action.REJUDGE_ONE, submission, {
                "exam_id": submission.exam_id, "problem_id": submission.problem_id,
                "previous_verdict": submission.verdict, "previous_test_score": submission.test_score,
            })
        # Queue it only once the reset is saved, so the worker finds it "queued".
        transaction.on_commit(lambda: queue_submission(submission.pk))
    return True


def rejudge_problem(exam, problem, actor=None):
    """Rejudge every Submit of this problem in this test. Returns (queued, skipped because in progress)."""
    ids = list(
        Submission.objects.filter(exam=exam, problem=problem, kind=Submission.Kind.SUBMIT)
        .order_by("created_at", "id")
        .values_list("pk", flat=True)
    )
    queued = sum(1 for submission_id in ids if rejudge_submission(submission_id, actor, log=False))
    skipped = len(ids) - queued
    record(actor, AuditLog.Action.REJUDGE_PROBLEM, exam, {
        "problem_id": problem.pk, "problem": problem.title, "queued": queued, "skipped": skipped,
    })
    return queued, skipped

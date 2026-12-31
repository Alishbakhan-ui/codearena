"""
Stuck submissions: queued or running for longer than STUCK_AFTER_MINUTES.
Used by "python manage.py requeue_stuck" and by the admin's
/manage/submissions/ page, so both follow the same rules.

Why requeueing is safe:
- The judge task's hard time limit (9 min, judge/tasks.py) is shorter than
  STUCK_AFTER_MINUTES (10), so a submission counted as stuck has no task
  still judging it.
- Each stuck row is locked (skip_locked) and checked again before its status
  is reset to "queued", so two admins clicking at once do not reset one row twice.
- If a submission ends up in the queue twice anyway, judge_submission claims it
  with one atomic UPDATE, so only one copy judges it.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .constants import STUCK_AFTER_MINUTES
from .models import Submission
from .services import queue_submission


def stuck_filter(now=None, minutes=STUCK_AFTER_MINUTES):
    cutoff = (now or timezone.now()) - timedelta(minutes=minutes)
    return Q(status=Submission.Status.QUEUED, created_at__lt=cutoff) | Q(
        status=Submission.Status.RUNNING, started_at__lt=cutoff
    )


def stuck_submissions(now=None, minutes=STUCK_AFTER_MINUTES):
    return Submission.objects.filter(stuck_filter(now, minutes))


def requeue_stuck(now=None, minutes=STUCK_AFTER_MINUTES):
    """Reset every stuck submission to "queued" and queue it again. Returns the list of ids."""
    with transaction.atomic():
        ids = list(
            stuck_submissions(now, minutes)
            .select_for_update(skip_locked=True)
            .order_by("created_at", "id")
            .values_list("pk", flat=True)
        )
        # Back to "queued" so the task may claim it again (see judge_submission).
        # The stuck condition is part of the UPDATE, so a row that changed meanwhile is left alone.
        Submission.objects.filter(stuck_filter(now, minutes), pk__in=ids).update(status=Submission.Status.QUEUED)
        # Queue them only once the reset is saved, so the worker finds them "queued".
        transaction.on_commit(lambda: [queue_submission(submission_id) for submission_id in ids])
    return ids

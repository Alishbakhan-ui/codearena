"""
Celery tasks of the exam side (task 5C-2). They run in the worker.

Celery with the Redis broker can deliver a task with a far eta MORE THAN ONCE
(after the visibility timeout). Both tasks are therefore idempotent: they
re-check every condition when they run and record what was done
(ExamAttempt.auto_submitted_at, ExamNotice), so a second delivery does nothing.
"""
import logging

from celery import shared_task
from celery.signals import worker_ready
from django.core.management import call_command
from django.db import OperationalError, connections

from .autosubmit import run_autosubmit, schedule_autosubmit
from .notices import send_reminders

logger = logging.getLogger(__name__)

TASK_OPTIONS = {
    "acks_late": True,
    "autoretry_for": (OperationalError,),
    "max_retries": 3,
    "retry_backoff": 10,
    "retry_jitter": False,
}


@shared_task(bind=True, **TASK_OPTIONS)
def autosubmit_attempt(self, attempt_id):
    """eta = ends_at + 15 s (scheduled by start_attempt). See attempts/autosubmit.py."""
    result = run_autosubmit(attempt_id)
    if result.status == "not_ended" and result.ends_at is not None:
        schedule_autosubmit(attempt_id, result.ends_at)  # Delivered too early: again after the end.
    if result.skipped:
        logger.info("Auto-submit of attempt %s skipped problems: %s", attempt_id, result.skipped)
    return result.status


@shared_task(bind=True, **TASK_OPTIONS)
def send_exam_reminder(self, exam_id, opens_at_timestamp):
    """eta = opens_at - 1 hour (scheduled when the test is published). See attempts/notices.py."""
    return send_reminders(exam_id, opens_at_timestamp)


@worker_ready.connect
def _autosubmit_expired_on_start(**kwargs):
    """
    Safety net, once when the worker starts (like the sandbox cleanup in
    judge/tasks.py): auto-submit attempts whose time ran out while the worker
    was down or whose task was lost.
    """
    try:
        call_command("autosubmit_expired")
    except Exception:  # Never stop the worker from starting.
        logger.exception("Worker start: autosubmit_expired failed")
    finally:
        connections.close_all()

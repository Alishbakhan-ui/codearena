"""
Exam emails (task 5C-2). All of them go through notifications.emails.queue_email,
so they are sent by the Celery send_email_task and logged in EmailLog.

- notify_assigned(exam, students=None)
                                "Test assigned": once per assigned active student (ExamNotice),
                                when the test is published (all assigned students) or students are
                                added to a published test (students=only the ones just added)
- schedule_reminder(exam)       queues tasks.send_exam_reminder for opens_at - 1 hour
- send_reminders(exam_id, ...)  run by that task: re-checks everything, once per student (ExamNotice)
- notify_submission_received    after a Submit in a test: at most one per student and problem per 10 minutes
- notify_autosubmitted          ONE combined email for all auto-submits of one attempt

None of these ever raises: a failed email must never block or crash what the
user did. Subjects are always one line (a title with a line break must not
break the email header) and fit EmailLog.subject.
"""
import logging
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.timefmt import format_datetime
from notifications.emails import queue_email
from notifications.models import EmailLog
from problems.models import Exam

from .models import ExamAttempt, ExamNotice

logger = logging.getLogger(__name__)

KARACHI = ZoneInfo("Asia/Karachi")
REMINDER_BEFORE = timedelta(hours=1)
SUBMISSION_EMAIL_EVERY_SECONDS = 10 * 60
SUBJECT_MAX = 200  # EmailLog.subject holds 255.
RESULT_LATER = "Your result will be visible when your teacher releases results."


# --- Helpers ---------------------------------------------------------------------------

def one_line(text, limit=SUBJECT_MAX):
    """Collapse every run of whitespace (line breaks included) into one space, and cut to limit."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def karachi_time(moment):
    """ "Wed 30 Dec 2026, 11:30 PM" (core/timefmt.py, Pakistan time)."""
    return format_datetime(moment, weekday=True)


def _queue(to_email, subject, template_name, context, email_type):
    """queue_email, but never raises (rendering the template could)."""
    try:
        queue_email(
            to_email=to_email, subject=one_line(subject), template_name=template_name, context=context,
            email_type=email_type,
        )
        return True
    except Exception:
        logger.exception("Could not queue the %s email to %s", email_type, to_email)
        return False


def _assigned_students(exam):
    return exam.assigned_students.filter(is_active=True, role=User.Role.STUDENT).order_by("pk")


def _claim(exam, student, kind):
    """Record that this email goes out. True only for the first caller (the unique constraint decides)."""
    try:
        with transaction.atomic():
            _, created = ExamNotice.objects.get_or_create(exam=exam, student=student, kind=kind)
        return created
    except IntegrityError:
        return False


def _exam_context(exam, student):
    return {
        "student": student,
        "exam": exam,
        "opens": karachi_time(exam.opens_at),
        "closes": karachi_time(exam.closes_at),
        "duration": exam.duration_minutes,
        # The access code only for a test without a password (with a password,
        # the code alone must not be enough, so it is not put in an email).
        "access_code": "" if exam.has_password else exam.access_code,
        "has_password": exam.has_password,
        "join_link": settings.SITE_URL + reverse("student_join"),
    }


# --- Test assigned ---------------------------------------------------------------------------

def notify_assigned(exam, students=None):
    """
    Email every assigned active student of a published test who has not had the
    "test assigned" email yet. Returns how many emails were queued.

    students: only these students (users or pks), e.g. the ones just added by the
    test form or a CSV import, so students who were already on the test are never
    emailed by that change. None means every assigned student (used on publish).
    """
    try:
        if not exam.is_published:
            return 0
        recipients = _assigned_students(exam)
        if students is not None:
            pks = [getattr(student, "pk", student) for student in students]
            if not pks:
                return 0
            recipients = recipients.filter(pk__in=pks)
        queued = 0
        for student in recipients:
            if not _claim(exam, student, ExamNotice.Kind.ASSIGNED):
                continue
            context = _exam_context(exam, student)
            transaction.on_commit(
                lambda email=student.email, context=context: _queue(
                    email, f"New test: {exam.title}", "emails/test_assigned.txt", context,
                    EmailLog.Type.TEST_ASSIGNED,
                )
            )
            queued += 1
        return queued
    except Exception:
        logger.exception("Could not send the test assigned emails of test %s", exam.pk)
        return 0


# --- Reminder one hour before the test opens --------------------------------------------------

def schedule_reminder(exam, now=None):
    """
    Queue the reminder task for opens_at - 1 hour, only if that is in the future.
    The task re-checks everything when it runs, so scheduling twice is harmless.
    Returns True if a task was queued. Never raises.
    """
    try:
        now = now or timezone.now()
        eta = exam.opens_at - REMINDER_BEFORE
        if not exam.is_published or eta <= now:
            return False
        from .tasks import send_exam_reminder

        send_exam_reminder.apply_async(args=[exam.pk, exam.opens_at.timestamp()], eta=eta)
        return True
    except Exception:
        logger.exception("Could not schedule the reminder of test %s", exam.pk)
        return False


def send_reminders(exam_id, opens_at_timestamp, now=None):
    """
    Run by the reminder task. Emails the assigned active students who have not
    started and have not had a reminder for this test, but only if the test is
    still published, has not opened yet, and opens_at is the one the task was
    scheduled for (if the teacher moved it, a newer task takes over).
    Returns how many emails were queued.
    """
    now = now or timezone.now()
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None or not exam.is_published:
        return 0
    if abs(exam.opens_at.timestamp() - float(opens_at_timestamp)) > 1:
        return 0
    if now >= exam.opens_at:
        return 0
    started = ExamAttempt.objects.filter(exam=exam, started_at__isnull=False).values("student_id")
    minutes = max(1, round((exam.opens_at - now).total_seconds() / 60))
    queued = 0
    for student in _assigned_students(exam).exclude(pk__in=started):
        if not _claim(exam, student, ExamNotice.Kind.REMINDER):
            continue
        context = {**_exam_context(exam, student), "minutes": minutes}
        transaction.on_commit(
            lambda email=student.email, context=context: _queue(
                email, f"Reminder: {exam.title} opens in about 1 hour", "emails/test_reminder.txt", context,
                EmailLog.Type.TEST_REMINDER,
            )
        )
        queued += 1
    return queued


# --- Submission received ---------------------------------------------------------------------------

def notify_submission_received(submission):
    """
    "We received your submission" after a student's Submit inside a test (not
    Runs, not auto-submits). At most one per student and problem every 10
    minutes (cache.add is atomic). Returns True if an email was queued.
    """
    try:
        if submission.exam_id is None or submission.kind != submission.Kind.SUBMIT or submission.auto_submitted:
            return False
        key = f"submission-received-email:{submission.user_id}:{submission.problem_id}"
        if not cache.add(key, submission.pk, timeout=SUBMISSION_EMAIL_EVERY_SECONDS):
            return False
        context = {
            "student": submission.user,
            "exam": submission.exam,
            "problem": submission.problem,
            "language": submission.get_language_display(),
            "received": karachi_time(submission.created_at),
            "result_later": RESULT_LATER,
            "link": settings.SITE_URL + reverse("student_test", args=[submission.exam_id]),
        }
        transaction.on_commit(
            lambda: _queue(
                submission.user.email, f"Submission received: {submission.problem.title}",
                "emails/submission_received.txt", context, EmailLog.Type.SUBMISSION_RECEIVED,
            )
        )
        return True
    except Exception:
        logger.exception("Could not send the submission received email of submission %s", submission.pk)
        return False


def notify_autosubmitted(attempt, submissions):
    """ONE email listing every auto-submit of an attempt (called once, by run_autosubmit)."""
    try:
        if not submissions:
            return False
        context = {
            "student": attempt.student,
            "exam": attempt.exam,
            "items": [
                {
                    "problem": submission.problem,
                    "language": submission.get_language_display(),
                    "received": karachi_time(submission.created_at),
                }
                for submission in submissions
            ],
            "result_later": RESULT_LATER,
            "link": settings.SITE_URL + reverse("student_test", args=[attempt.exam_id]),
        }
        return _queue(
            attempt.student.email, f"Time is up: your code for {attempt.exam.title} was submitted",
            "emails/auto_submitted.txt", context, EmailLog.Type.SUBMISSION_RECEIVED,
        )
    except Exception:
        logger.exception("Could not send the auto-submit email of attempt %s", attempt.pk)
        return False

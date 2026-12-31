"""
The rules of the student side, checked on the server (views only call these).

- join_exam:          access code (+ password) -> an ExamAttempt
- start_attempt:      starts the timer (only after the integrity notice was accepted)
                      and schedules the server auto-submit (attempts/autosubmit.py)
- submit_code:        Run / Submit inside a running attempt (uses judge.services)
- save_draft:         autosave
- record_tab_switch:  counts tab switches and flags the attempt after 3
- record_integrity_event: tab switches, blocked paste attempts, fullscreen exits
"""
import logging

from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from core.timefmt import format_datetime
from judge.models import Submission
from judge.services import SubmissionRefused, create_submission
from problems.constants import MAX_CODE_CHARS
from problems.models import Exam

from .grading import attempt_result
from .models import FLAG_AFTER_TAB_SWITCHES, CodeDraft, ExamAttempt, TabSwitchEvent

logger = logging.getLogger(__name__)

# Wrong access codes / passwords: at most this many per student in JOIN_WINDOW_SECONDS.
MAX_JOIN_FAILURES = 10
JOIN_WINDOW_SECONDS = 15 * 60


class JoinRefused(Exception):
    """The student cannot join. The message is shown to the student."""


class AttemptClosed(SubmissionRefused):
    """The attempt is not running (time is up, finished, or not started)."""


def _local(moment):
    return format_datetime(moment)


# --- Joining -----------------------------------------------------------------

def _join_failure_key(student):
    return f"join-failures:user:{student.pk}"


def _record_join_failure(student):
    key = _join_failure_key(student)
    cache.add(key, 0, timeout=JOIN_WINDOW_SECONDS)  # The window starts at the first failure.
    try:
        cache.incr(key)
    except ValueError:  # The key expired between add() and incr().
        cache.set(key, 1, timeout=JOIN_WINDOW_SECONDS)


def join_exam(student, access_code, password=""):
    """
    Return (attempt, created). Raises JoinRefused with a message for the student.
    A student who already joined gets the same attempt back.
    """
    if (cache.get(_join_failure_key(student)) or 0) >= MAX_JOIN_FAILURES:
        raise JoinRefused("Too many wrong codes or passwords. Wait 15 minutes and try again.")

    code = (access_code or "").strip().upper()
    exam = Exam.objects.filter(access_code=code).first() if code else None
    if exam is None:
        _record_join_failure(student)
        raise JoinRefused("No test has this access code. Check the code and try again.")
    if not exam.is_published:
        raise JoinRefused("This test is not published yet. Ask your teacher when it will be available.")

    existing = ExamAttempt.objects.filter(student=student, exam=exam).first()
    if existing is not None:
        return existing, False

    if timezone.now() >= exam.closes_at:
        raise JoinRefused(f"This test has already ended (it closed on {_local(exam.closes_at)}).")
    # A test with a list of students is only for those students.
    assigned = exam.assigned_students.all()
    if assigned.exists() and not assigned.filter(pk=student.pk).exists():
        raise JoinRefused("You are not on the student list for this test. Ask your teacher.")
    if exam.has_password and not exam.check_password(password or ""):
        _record_join_failure(student)
        raise JoinRefused("This test needs a password, and the password is missing or wrong.")

    return ExamAttempt.objects.get_or_create(student=student, exam=exam)


# --- Starting and finishing --------------------------------------------------

RULES_NOT_ACCEPTED = "Tick the box to confirm you have read the notice about recorded events, then start the test."


def start_attempt(attempt, accepted_rules=False):
    """
    Start the timer. Raises JoinRefused if the test cannot be started now, or
    if the student did not accept the integrity notice (accepted_rules).
    Schedules the server auto-submit for ends_at + a few seconds.
    """
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update().select_related("exam").get(pk=attempt.pk)
        if attempt.started_at is not None:
            return attempt
        exam = attempt.exam
        now = timezone.now()
        if not accepted_rules:
            raise JoinRefused(RULES_NOT_ACCEPTED)
        if not exam.is_published:
            raise JoinRefused("This test is not available any more. Ask your teacher.")
        if now < exam.opens_at:
            raise JoinRefused(f"This test has not started yet. It opens on {_local(exam.opens_at)}.")
        if now >= exam.closes_at:
            raise JoinRefused("This test has already ended.")
        attempt.started_at = now
        attempt.ends_at = min(now + timedelta(minutes=exam.duration_minutes), exam.closes_at)
        attempt.accepted_rules_at = now
        attempt.save(update_fields=["started_at", "ends_at", "accepted_rules_at"])

        from .autosubmit import schedule_autosubmit  # Imported here: autosubmit.py imports this module.

        attempt_id, ends_at = attempt.pk, attempt.ends_at
        transaction.on_commit(lambda: schedule_autosubmit(attempt_id, ends_at))
    return attempt


def finish_attempt(attempt):
    """The student hands in early. Afterwards nothing can be run, submitted or saved."""
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update().select_related("exam").get(pk=attempt.pk)
        if attempt.is_running():
            attempt.submitted_at = timezone.now()
            attempt.save(update_fields=["submitted_at"])
    return attempt


# --- Run and Submit ----------------------------------------------------------

def submissions_used(attempt, problem):
    """Submits counted against the limit. An Internal Error is not the student's fault, so it does not count."""
    return (
        Submission.objects.filter(
            user_id=attempt.student_id, exam_id=attempt.exam_id, problem=problem, kind=Submission.Kind.SUBMIT
        )
        .exclude(status=Submission.Status.INTERNAL_ERROR)
        .count()
    )


def submit_code(attempt, problem, language, code, kind, custom_input=""):
    """
    Run (public tests + custom input) or Submit (all tests) inside a running attempt.
    Raises AttemptClosed when time is up and SubmissionRefused for other reasons.
    """
    with transaction.atomic():
        # Lock the attempt: "time left" and "submissions left" are checked and the
        # submission is saved before another request for this attempt can do the same.
        attempt = ExamAttempt.objects.select_for_update().select_related("exam").get(pk=attempt.pk)
        if not attempt.can_work():
            raise AttemptClosed("Time is up. Run and Submit are closed for this test.")
        exam = attempt.exam
        if language not in exam.allowed_languages:
            raise SubmissionRefused("This language is not allowed in this test.")
        if kind == Submission.Kind.SUBMIT and submissions_used(attempt, problem) >= exam.max_submissions_per_problem:
            raise SubmissionRefused(
                f"You have used all {exam.max_submissions_per_problem} submissions for this problem."
            )

        submission = create_submission(
            user=attempt.student, problem=problem, language=language, code=code, kind=kind,
            custom_input=custom_input, exam=exam,
        )
        if attempt.flagged_for_review:
            Submission.objects.filter(pk=submission.pk).update(flagged_for_review=True)
            submission.flagged_for_review = True

    if kind == Submission.Kind.SUBMIT:
        # "Submission received" email (at most one per problem per 10 minutes).
        # Never raises: a failed email must not fail the Submit.
        from .notices import notify_submission_received

        notify_submission_received(submission)
    return submission


# --- Autosave ----------------------------------------------------------------

def save_draft(attempt, problem, language, code):
    """Save the editor's code. Raises AttemptClosed after the attempt has ended."""
    if not attempt.can_work():
        raise AttemptClosed("Time is up. Your code can no longer be saved.")
    if language not in attempt.exam.allowed_languages:
        raise SubmissionRefused("This language is not allowed in this test.")
    if len(code) > MAX_CODE_CHARS:
        raise SubmissionRefused(f"The code is too long (at most {MAX_CODE_CHARS:,} characters).")
    draft, _ = CodeDraft.objects.update_or_create(
        student=attempt.student, problem=problem, attempt=attempt, language=language, defaults={"code": code}
    )
    return draft


# --- Tab switches ------------------------------------------------------------

class InvalidEventType(ValueError):
    """The integrity event type is not one of TabSwitchEvent.EventType."""


# The same event reported again within this time is stored once.
EVENT_MIN_GAP = {
    TabSwitchEvent.EventType.TAB_SWITCH: timedelta(seconds=1),  # blur + hidden are one switch.
    TabSwitchEvent.EventType.PASTE_ATTEMPT: timedelta(seconds=2),
    TabSwitchEvent.EventType.FULLSCREEN_EXIT: timedelta(seconds=1),
}


def record_integrity_event(attempt, event_type, kind=""):
    """
    Store one integrity event of a running attempt (see TabSwitchEvent).
    Tab switches go through record_tab_switch (count + flag); paste attempts
    and fullscreen exits are only stored. Raises InvalidEventType for an
    unknown type. Returns the updated attempt.
    """
    if event_type not in TabSwitchEvent.EventType.values:
        raise InvalidEventType(event_type)
    if event_type == TabSwitchEvent.EventType.TAB_SWITCH:
        return record_tab_switch(attempt, kind)
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update().select_related("exam").get(pk=attempt.pk)
        if not attempt.is_running():
            return attempt
        last = attempt.tab_switches.filter(event_type=event_type).order_by("-created_at").first()
        if last is not None and timezone.now() - last.created_at < EVENT_MIN_GAP[event_type]:
            return attempt
        TabSwitchEvent.objects.create(attempt=attempt, kind="", event_type=event_type)
    return attempt


def record_tab_switch(attempt, kind):
    """
    Count one tab switch (at most one per second). From the 3rd on, the attempt
    and all its submissions are flagged for the teacher. Nothing else happens.
    Paste attempts and fullscreen exits are not counted here.
    Returns the updated attempt.
    """
    if kind not in TabSwitchEvent.Kind.values:
        kind = TabSwitchEvent.Kind.HIDDEN
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update().select_related("exam").get(pk=attempt.pk)
        if not attempt.is_running():
            return attempt
        last = (
            attempt.tab_switches.filter(event_type=TabSwitchEvent.EventType.TAB_SWITCH)
            .order_by("-created_at").first()
        )
        if last is not None and timezone.now() - last.created_at < EVENT_MIN_GAP[TabSwitchEvent.EventType.TAB_SWITCH]:
            return attempt  # The same switch, reported twice (blur + hidden).

        TabSwitchEvent.objects.create(attempt=attempt, kind=kind, event_type=TabSwitchEvent.EventType.TAB_SWITCH)
        attempt.tab_switch_count += 1
        if attempt.tab_switch_count >= FLAG_AFTER_TAB_SWITCHES:
            attempt.flagged_for_review = True
        attempt.save(update_fields=["tab_switch_count", "flagged_for_review"])
        if attempt.flagged_for_review:
            Submission.objects.filter(
                user_id=attempt.student_id, exam_id=attempt.exam_id, flagged_for_review=False
            ).update(flagged_for_review=True)
    return attempt


# --- Results -----------------------------------------------------------------

def best_submissions(attempt):
    """
    {problem_id: the student's best finished Submit in this attempt}.
    Best = Accepted first, then the most test cases passed, then the latest.
    """
    best = {}
    submissions = Submission.objects.filter(
        user_id=attempt.student_id, exam_id=attempt.exam_id, kind=Submission.Kind.SUBMIT,
        status=Submission.Status.FINISHED,
    ).order_by("created_at")
    for submission in submissions:
        key = (submission.verdict == "AC", submission.passed_count, submission.created_at)
        current = best.get(submission.problem_id)
        if current is None or key >= (current.verdict == "AC", current.passed_count, current.created_at):
            best[submission.problem_id] = submission
    return best


def attempt_marks(attempt):
    """
    (marks, out of) for an attempt: the counted score per problem (best or last
    Submit, wrong-attempt penalty, teacher overrides), see attempts/grading.py.
    Only shown to the student once results are released.
    """
    result = attempt_result(attempt)
    return result.total, result.out_of

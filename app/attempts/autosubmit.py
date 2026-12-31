"""
Auto-submit when the test time runs out (task 5C-2).

Two ways in, one set of rules:

1. The server, the real guarantee. start_attempt() schedules
   tasks.autosubmit_attempt with eta = ends_at + AUTOSUBMIT_DELAY; it calls
   run_autosubmit(). For every problem of the test, the latest CodeDraft
   saved BEFORE the attempt ended is submitted if it is newer than the
   student's last Submit for that problem (or there is no Submit) and its code
   differs from it. Code written after the end is never used: the server
   refuses to save drafts after the end, and drafts saved at or after the end
   are ignored anyway. The "autosubmit_expired" command does the same for
   attempts that were missed (worker down, queue lost); the worker runs it
   once when it starts.
2. The browser. In the last 10 seconds the solve page saves every change at
   once, saves once more at 0:00, then asks for ONE final submit of the open
   problem (final_submit()). The request carries no code: the server submits
   the latest draft saved BEFORE the end, by the same rule as above, and only
   within FINAL_SUBMIT_WINDOW after the end.

Celery with the Redis broker can deliver a task with a far eta more than
once, so everything here is idempotent: the attempt row is locked,
auto_submitted_at is set in the same transaction as the auto-submits, and an
attempt never gets two auto-submits for the same problem.

Auto-submits go through judge.services.create_submission like a click on
Submit (with auto_submitted=True): the submission limit and the "one in
progress per problem" rule apply, and a problem that breaks them is skipped
and logged.

A student who pressed "Finish test" handed in on purpose: nothing is
auto-submitted for them (the attempt is only marked as done).
"""
import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from judge.models import Submission
from judge.services import IN_PROGRESS, SubmissionRefused, create_submission
from problems.constants import MAX_CODE_CHARS

from .models import CodeDraft, ExamAttempt

logger = logging.getLogger(__name__)

# The server auto-submit runs this long after the end (the browser's final submit comes first).
AUTOSUBMIT_DELAY = timedelta(seconds=15)
# The browser's final submit is accepted only this long after the end.
FINAL_SUBMIT_WINDOW = timedelta(seconds=30)

TIME_UP_MESSAGE = "Time is up. Your last saved code was submitted."
ALREADY_MESSAGE = "Time is up. Your last saved code was already submitted."
SAME_CODE_MESSAGE = "Time is up. Your last submission already has your last saved code, so nothing new was submitted."


class FinalSubmitRefused(SubmissionRefused):
    """The browser's final submit was not accepted. The message is shown to the student."""


# --- Which drafts to submit (pure) ---------------------------------------------------

def same_code(first, second):
    """Equal apart from line endings and trailing spaces."""
    def normalized(code):
        return "\n".join(line.rstrip() for line in (code or "").strip().splitlines())

    return normalized(first) == normalized(second)


def select_drafts_to_submit(drafts, last_submits, ended_at):
    """
    {problem_id: draft} of the drafts to auto-submit. Pure: no database, so it is easy to test.

    drafts        objects with problem_id, language, code, updated_at (CodeDraft rows)
    last_submits  {problem_id: the student's latest Submit} (objects with created_at, language, code)
    ended_at      when the attempt ended

    Per problem, the latest draft saved BEFORE ended_at (drafts saved at or
    after it are ignored) is chosen if it has code, is newer than the last
    Submit (or there is none), and is not the same code in the same language.
    """
    latest = {}
    for draft in drafts:
        if draft.updated_at is None or draft.updated_at >= ended_at:
            continue
        current = latest.get(draft.problem_id)
        if current is None or draft.updated_at > current.updated_at:
            latest[draft.problem_id] = draft

    chosen = {}
    for problem_id, draft in latest.items():
        if not (draft.code or "").strip():
            continue  # The student cleared the editor: nothing to submit.
        last = last_submits.get(problem_id)
        if last is not None:
            if draft.updated_at <= last.created_at:
                continue  # Already submitted after this draft was saved.
            if last.language == draft.language and same_code(last.code, draft.code):
                continue  # Saved again, but the same code as the last Submit.
        chosen[problem_id] = draft
    return chosen


# --- Shared checks -------------------------------------------------------------------------

def _skip_reason(attempt, problem):
    """Why an auto-submit for this problem must not be made now, or "" if it may."""
    exam = attempt.exam
    if Submission.objects.filter(
        user_id=attempt.student_id, exam_id=exam.pk, problem=problem, auto_submitted=True
    ).exists():
        return "already auto-submitted"
    from .services import submissions_used  # services.py imports this module lazily too.

    if submissions_used(attempt, problem) >= exam.max_submissions_per_problem:
        return "submission limit reached"
    if Submission.objects.filter(user_id=attempt.student_id, problem=problem, status__in=IN_PROGRESS).exists():
        return "a submission is still being judged"
    return ""


def _create_auto_submission(attempt, problem, language, code):
    submission = create_submission(
        user=attempt.student, problem=problem, language=language, code=code,
        kind=Submission.Kind.SUBMIT, exam=attempt.exam, auto_submitted=True,
    )
    if attempt.flagged_for_review:
        Submission.objects.filter(pk=submission.pk).update(flagged_for_review=True)
        submission.flagged_for_review = True
    return submission


# --- 1. The server auto-submit ----------------------------------------------------------------

@dataclass
class AutoSubmitResult:
    # done | already_done | not_ended | not_started | not_found | unpublished | finished_early
    status: str
    submissions: list = field(default_factory=list)
    skipped: dict = field(default_factory=dict)  # problem_id -> reason
    ends_at: object = None  # For not_ended: when the attempt ends (schedule again for then).


def run_autosubmit(attempt_id, now=None):
    """
    Auto-submit the last saved drafts of one attempt whose time ran out.
    Safe to call any number of times: only the first call after the end
    submits anything. Returns an AutoSubmitResult.
    """
    now = now or timezone.now()
    with transaction.atomic():
        attempt = (
            ExamAttempt.objects.select_for_update(of=("self",))
            .select_related("exam", "student").filter(pk=attempt_id).first()
        )
        if attempt is None:
            return AutoSubmitResult("not_found")
        if attempt.auto_submitted_at is not None:
            return AutoSubmitResult("already_done")
        if attempt.started_at is None:
            return AutoSubmitResult("not_started")
        exam = attempt.exam

        if attempt.submitted_at is not None:
            # "Finish test": the student handed in on purpose. Nothing is submitted.
            attempt.auto_submitted_at = now
            attempt.save(update_fields=["auto_submitted_at"])
            return AutoSubmitResult("finished_early")

        ended_at = attempt.deadline
        if now < ended_at:
            # Delivered too early (should not happen): try again after the end.
            return AutoSubmitResult("not_ended", ends_at=ended_at)
        if not exam.is_published:
            # The teacher unpublished the test: students may not submit. Not marked
            # as done, so autosubmit_expired tries again if it is published again.
            logger.info("Auto-submit of attempt %s skipped: the test is not published.", attempt.pk)
            return AutoSubmitResult("unpublished")

        entries = list(exam.exam_problems.select_related("problem"))
        drafts = [
            draft for draft in CodeDraft.objects.filter(
                attempt=attempt, problem_id__in=[entry.problem_id for entry in entries]
            )
            if draft.language in exam.allowed_languages and len(draft.code) <= MAX_CODE_CHARS
        ]
        last_submits = {}
        for submission in Submission.objects.filter(
            user_id=attempt.student_id, exam=exam, kind=Submission.Kind.SUBMIT
        ).defer("compile_output", "custom_input").order_by("created_at", "id"):
            last_submits[submission.problem_id] = submission  # The latest one wins.
        chosen = select_drafts_to_submit(drafts, last_submits, ended_at)

        result = AutoSubmitResult("done")
        for entry in entries:
            draft = chosen.get(entry.problem_id)
            if draft is None:
                continue
            reason = _skip_reason(attempt, entry.problem)
            if not reason:
                try:
                    result.submissions.append(
                        _create_auto_submission(attempt, entry.problem, draft.language, draft.code)
                    )
                    continue
                except SubmissionRefused as error:
                    reason = str(error)
            result.skipped[entry.problem_id] = reason
            logger.warning("Auto-submit of attempt %s, problem %s skipped: %s", attempt.pk, entry.problem_id, reason)

        attempt.auto_submitted_at = now
        attempt.save(update_fields=["auto_submitted_at"])

        # ONE email for all auto-submits of this attempt (including a final
        # submit the browser made a few seconds earlier).
        all_auto = list(
            Submission.objects.filter(user_id=attempt.student_id, exam=exam, auto_submitted=True)
            .select_related("problem").order_by("created_at", "id")
        )
        if all_auto:
            from .notices import notify_autosubmitted

            transaction.on_commit(lambda: notify_autosubmitted(attempt, all_auto))
    return result


def schedule_autosubmit(attempt_id, ends_at):
    """Queue the server auto-submit for ends_at + AUTOSUBMIT_DELAY. Never raises (autosubmit_expired is the backup)."""
    try:
        from .tasks import autosubmit_attempt

        autosubmit_attempt.apply_async(args=[attempt_id], eta=ends_at + AUTOSUBMIT_DELAY)
        return True
    except Exception:
        logger.exception("Could not schedule the auto-submit of attempt %s. autosubmit_expired will do it.", attempt_id)
        return False


def expired_attempt_ids(now=None):
    """Attempts whose time ran out (or that were finished early) and that were never auto-submitted."""
    cutoff = (now or timezone.now()) - AUTOSUBMIT_DELAY
    return list(
        ExamAttempt.objects.filter(started_at__isnull=False, auto_submitted_at__isnull=True)
        .filter(Q(submitted_at__isnull=False) | Q(ends_at__lte=cutoff) | Q(exam__closes_at__lte=cutoff))
        .order_by("pk").values_list("pk", flat=True)
    )


# --- 2. The browser's final submit -----------------------------------------------------------

NO_DRAFT_MESSAGE = "Time is up. There was no saved code to submit."


def final_submit(attempt, problem, now=None):
    """
    The solve page's one final submit at 0:00 for the open problem.
    Returns (submission or None, message for the student). Raises FinalSubmitRefused.

    The browser sends NO code: the server submits the latest CodeDraft of this
    problem saved BEFORE the end, by the same rule as the server auto-submit
    (select_drafts_to_submit). Code written after the end can therefore never
    be submitted (saving a draft after the end is refused). Accepted only
    within FINAL_SUBMIT_WINDOW after the end, and never twice for the same
    attempt and problem (shared with run_autosubmit).
    """
    now = now or timezone.now()
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update(of=("self",)).select_related("exam", "student").get(
            pk=attempt.pk
        )
        exam = attempt.exam
        if attempt.started_at is None or attempt.submitted_at is not None:
            raise FinalSubmitRefused("This attempt did not run out of time, so there is nothing to submit.")
        ended_at = attempt.deadline
        if now < ended_at:
            raise FinalSubmitRefused("Time is not up yet. Use Submit.")
        if now > ended_at + FINAL_SUBMIT_WINDOW:
            raise FinalSubmitRefused("Time is up. The final submit is only accepted right after the end.")
        if not exam.is_published:
            raise FinalSubmitRefused("This test is not available any more.")

        if attempt.auto_submitted_at is not None or Submission.objects.filter(
            user_id=attempt.student_id, exam=exam, problem=problem, auto_submitted=True
        ).exists():
            return None, ALREADY_MESSAGE

        drafts = [
            draft for draft in CodeDraft.objects.filter(attempt=attempt, problem=problem)
            if draft.language in exam.allowed_languages and len(draft.code) <= MAX_CODE_CHARS
        ]
        before_end = [draft for draft in drafts if draft.updated_at < ended_at]
        latest = max(before_end, key=lambda draft: draft.updated_at, default=None)
        if latest is None or not latest.code.strip():
            return None, NO_DRAFT_MESSAGE
        last = (
            Submission.objects.filter(user_id=attempt.student_id, exam=exam, problem=problem,
                                      kind=Submission.Kind.SUBMIT)
            .order_by("-created_at", "-id").first()
        )
        chosen = select_drafts_to_submit(drafts, {problem.pk: last} if last else {}, ended_at).get(problem.pk)
        if chosen is None:
            return None, SAME_CODE_MESSAGE

        reason = _skip_reason(attempt, problem)
        if reason:
            logger.warning("Final submit of attempt %s, problem %s refused: %s", attempt.pk, problem.pk, reason)
            raise FinalSubmitRefused(f"Time is up. Your code could not be submitted: {reason}.")
        try:
            submission = _create_auto_submission(attempt, problem, chosen.language, chosen.code)
        except SubmissionRefused as error:  # E.g. the language was turned off by the admin.
            raise FinalSubmitRefused(f"Time is up. Your code could not be submitted: {error}") from error
    return submission, TIME_UP_MESSAGE

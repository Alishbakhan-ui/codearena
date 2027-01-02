"""
The AI judge wiring (Task 6): when a student's Submit has been judged, its
code gets a second opinion from the AI (judge/ai_judge/), stored in AIReview.

ORDER AND SAFETY
- The test score is saved first (judge/tasks.py _save_evaluation). Only then
  is after_judging() called, inside a try/except: the AI can never block,
  delay or change judging. Any AI problem only means "AI review failed" or
  "skipped", and the final score is then the test score.
- Reviewed: student Submits in a test (auto-submits too). Never: Runs, a
  teacher's Try code (no test) or the reference check.
- Queued only if the admin switched the AI judge on (core.platform), the
  problem gives the AI judge more than 0% and an AI provider, key and model
  are set in .env (client.is_ai_configured). Otherwise the review is
  "skipped" with the reason, and no AI request is made.
- One review per submission (OneToOne). A re-run resets the same row and
  gives it a new run_id, so the result of an older, still running task is
  dropped instead of overwriting the new one.
- Network errors and timeouts are retried up to AI_MAX_RETRIES (2) times
  with backoff (judge/tasks.py ai_review_submission), then "failed".

WHAT IS SENT: see judge/ai_judge/review.py (no test case data, only counts).

FINAL SCORE AND FLAG (apply_review): Submission.ai_score / final_score, and
the disagreement flag. A flag never changes marks by itself.
"""
import logging
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.audit import record
from core.models import AuditLog
from core.platform import is_ai_judge_enabled

from .ai_judge.client import AIError, get_config, is_ai_configured
from .ai_ratelimit import RERUN_ONE, RERUN_PROBLEM, take_ai_rerun_slot, too_many_ai_reruns_message
from .ai_judge.review import InvalidAIResponse, cut_raw, is_safe_prompt_version, review_code
from .models import AIReview, Submission

logger = logging.getLogger(__name__)

AI_MAX_RETRIES = 2
AI_RETRY_BACKOFF_SECONDS = 10  # 10 s, then 20 s.
RETRY = "retry"  # run_ai_review_job() result: the task should retry later.

IN_PROGRESS = (Submission.Status.QUEUED, Submission.Status.RUNNING)

# Flag rules (apply_review).
HIGH_PASS_PERCENT = 80
LOW_PASS_PERCENT = 30
LOW_AI_SCORE = 40
HIGH_AI_SCORE = 80

NOT_AVAILABLE = "AI review not available"
SKIP_NOT_JUDGED = "The submission was not judged (internal error), so there is nothing to review."
SKIP_SWITCHED_OFF = "The AI judge is switched off in the platform settings."
SKIP_ZERO_WEIGHT = "This problem gives the AI judge 0% of the marks."
SKIP_NOT_CONFIGURED = "No AI provider, API key or model is set on the server (.env)."
SKIP_UNSAFE_PROMPT = (
    "AI_PROMPT_VERSION in .env is not a prompt the live judge may use "
    "(only one that treats student code as data, such as v3)."
)
ERROR_INVALID = "Invalid AI response."
ERROR_PROMPT_VERSION = "Unknown AI prompt version (AI_PROMPT_VERSION in .env)."
ERROR_INTERNAL = "AI review failed (internal error)."
ERROR_QUEUE = "Could not start the AI review: the job queue is not available."


# --- When may the AI review a submission? --------------------------------------------

def availability_reason(problem):
    """Why the AI judge cannot review this problem's submissions right now, or "" (it can)."""
    if not is_ai_judge_enabled():
        return SKIP_SWITCHED_OFF
    if (problem.ai_weight_percent or 0) <= 0:
        return SKIP_ZERO_WEIGHT
    if not is_ai_configured():
        return SKIP_NOT_CONFIGURED
    if not is_safe_prompt_version(get_config().prompt_version):
        return SKIP_UNSAFE_PROMPT
    return ""


def skip_reason(submission):
    """Why this submission is not reviewed, or "" (it is)."""
    if submission.status != Submission.Status.FINISHED or submission.test_score is None:
        return SKIP_NOT_JUDGED
    return availability_reason(submission.problem)


def is_reviewable(submission):
    """Only a student's Submit in a test: never a Run or a teacher's Try code."""
    return submission.kind == Submission.Kind.SUBMIT and submission.exam_id is not None


# --- Final score and flag -------------------------------------------------------------

def flag_reason_for(submission, review):
    """Why the AI's opinion and the tests disagree (or the code looks hard-coded), or ""."""
    if review is None or not review.is_done:
        return ""
    reasons = []
    if review.hard_coded_suspected:
        reasons.append("The AI suspects hard-coded answers.")
    if review.prompt_injection_detected:
        reasons.append("The AI found text in the code that tries to steer the judge.")
    if submission.total_count:
        percent = 100 * submission.passed_count / submission.total_count
        shown = f"{percent:.0f}%"
        if percent >= HIGH_PASS_PERCENT:
            if review.assessment == AIReview.Assessment.INCORRECT:
                reasons.append(f"Tests passed {shown}, but the AI says the code is incorrect.")
            elif review.score < LOW_AI_SCORE:
                reasons.append(f"Tests passed {shown}, but the AI score is only {review.score}.")
        elif percent < LOW_PASS_PERCENT and review.score > HIGH_AI_SCORE:
            reasons.append(f"Tests passed only {shown}, but the AI score is {review.score}.")
    return " ".join(reasons)[:300]


def _attempt_is_flagged(submission):
    from attempts.models import ExamAttempt

    return ExamAttempt.objects.filter(
        student_id=submission.user_id, exam_id=submission.exam_id, flagged_for_review=True
    ).exists()


def apply_review(submission, review):
    """
    Store Submission.ai_score, final_score and the AI flag from the review.
    Done: final = combine_scores(...). Skipped, failed or pending: final = test score.
    Submission.flagged_for_review is shared with the tab-switch flag: the AI
    only sets it, and clears only a flag it set itself (and only if the
    attempt is not flagged for other reasons).
    """
    from attempts.grading import combine_scores

    problem = submission.problem
    done = review is not None and review.is_done
    ai_score = float(review.score) if done else None
    if submission.test_score is None:
        final = None
    elif done:
        final = combine_scores(submission.test_score, review.score, problem.marks,
                               problem.test_weight_percent, problem.ai_weight_percent)
    else:
        final = submission.test_score

    previous_reason = review.flag_reason if review is not None else ""
    reason = flag_reason_for(submission, review)
    if reason:
        flagged = True
    elif previous_reason:
        flagged = _attempt_is_flagged(submission)
    else:
        flagged = submission.flagged_for_review

    if review is not None and review.flag_reason != reason:
        review.flag_reason = reason
        AIReview.objects.filter(pk=review.pk).update(flag_reason=reason)
    Submission.objects.filter(pk=submission.pk).update(ai_score=ai_score, final_score=final,
                                                       flagged_for_review=flagged)
    submission.ai_score, submission.final_score, submission.flagged_for_review = ai_score, final, flagged


# --- Starting a review ----------------------------------------------------------------

def _begin(submission, review):
    """
    (Re)start the review of a locked submission: "skipped" with the reason, or
    "pending" with a new run_id and queued once the transaction is saved.
    Call inside transaction.atomic() with the submission row locked.
    """
    if review is None:
        review = AIReview(submission=submission)
    old_flag = review.flag_reason
    review.clear_result()
    review.flag_reason = old_flag  # apply_review() needs it to undo a flag it set before.
    reason = skip_reason(submission)
    config = get_config()
    if reason:
        review.status = AIReview.Status.SKIPPED
        review.run_id = ""
        review.error_message = reason
        review.finished_at = timezone.now()
    else:
        review.status = AIReview.Status.PENDING
        review.run_id = uuid.uuid4().hex
        review.provider = config.provider[:20]
        review.model = config.model[:100]
        review.prompt_version = config.prompt_version[:20]
        review.queued_at = timezone.now()
    review.save()
    apply_review(submission, review)
    if review.status == AIReview.Status.PENDING:
        submission_id, run_id = submission.pk, review.run_id
        transaction.on_commit(lambda: queue_ai_review(submission_id, run_id))
    return review


def after_judging(submission):
    """
    Called by the judge after a Submit's test score is saved. Starts the AI
    review (or records why it is skipped). After a rejudge, an existing review
    is kept (the code did not change) and only the final score and flag
    follow the new test result. Returns the AIReview, or None (not reviewable).
    """
    if not is_reviewable(submission):
        return None
    with transaction.atomic():
        locked = Submission.objects.select_for_update(of=("self",)).select_related("problem").get(pk=submission.pk)
        review = AIReview.objects.filter(submission=locked).first()
        if review is not None:
            apply_review(locked, review)
            return review
        return _begin(locked, None)


def queue_ai_review(submission_id, run_id):
    """Never raises. If the queue is down, the review is marked failed (the score is not affected)."""
    from .tasks import ai_review_submission

    try:
        ai_review_submission.delay(submission_id, run_id)
    except Exception:
        logger.exception("Could not queue the AI review of submission %s", submission_id)
        finish_review(submission_id, run_id, AIReview.Status.FAILED, error_message=ERROR_QUEUE)


# --- Re-running (teacher actions, audited) -----------------------------------------------

class AIRerunRefused(Exception):
    """The re-run was not started. The message is shown to the teacher."""


class AIRerunRateLimited(AIRerunRefused):
    """Too many re-runs (judge/ai_ratelimit.py). retry_after: seconds to wait. Nothing was queued or counted."""

    def __init__(self, retry_after):
        self.retry_after = retry_after
        super().__init__(too_many_ai_reruns_message(retry_after))


ALREADY_RUNNING = "The AI review is already running for this submission."
# A pending review queued longer ago than this (or never: no queued_at) is stuck, e.g.
# its worker died, and may be re-run. A fresh pending one is refused (ALREADY_RUNNING).
STUCK_AFTER = timedelta(minutes=10)


def is_fresh_pending(review, now=None):
    """Pending and queued less than STUCK_AFTER ago: the re-run buttons refuse it."""
    if review is None or review.status != AIReview.Status.PENDING or review.queued_at is None:
        return False
    now = now or timezone.now()
    return now - review.queued_at < STUCK_AFTER


def _take_slot(kind, actor):
    """Count one press of a re-run button (only for a logged-in user). Raises AIRerunRateLimited."""
    if actor is None or not getattr(actor, "is_authenticated", False):
        return
    wait = take_ai_rerun_slot(kind, actor.pk)
    if wait:
        raise AIRerunRateLimited(wait)


def rerun_ai_review(submission_id, actor=None, log=True, rate_limit=False):
    """
    Start the AI review of one submission again. The caller checked that the
    actor owns the submission's test (or is an admin). Raises AIRerunRefused
    (also while its review is pending and not stuck: is_fresh_pending). rate_limit=True: the actor's
    "Re-run AI review" limit is counted, only once every other check passed.
    """
    with transaction.atomic():
        submission = Submission.objects.select_for_update(of=("self",)).select_related("problem").get(pk=submission_id)
        if not is_reviewable(submission):
            raise AIRerunRefused("Only Submits in a test get an AI review.")
        if submission.status in IN_PROGRESS:
            raise AIRerunRefused("This submission is being judged right now. Try again once it has finished.")
        reason = skip_reason(submission)
        if reason:
            raise AIRerunRefused(f"{NOT_AVAILABLE}: {reason}")
        review = AIReview.objects.select_for_update().filter(submission=submission).first()
        if is_fresh_pending(review):
            raise AIRerunRefused(ALREADY_RUNNING)
        if rate_limit:
            _take_slot(RERUN_ONE, actor)
        previous = review.status if review is not None else ""
        _begin(submission, review)
        if log:
            record(actor, AuditLog.Action.AI_REVIEW_RERUN_ONE, submission, {
                "exam_id": submission.exam_id, "problem_id": submission.problem_id, "previous_status": previous,
            })
    return True


def rerun_ai_for_problem(exam, problem, actor=None, rate_limit=False):
    """
    Re-run the AI review of every judged Submit of this problem in this test.
    Submissions still being judged, or whose AI review is pending and not
    stuck (is_fresh_pending), are skipped. Returns (queued, skipped). rate_limit=True: the actor's
    "Re-run AI for all" limit is counted (one press), after the availability check.
    """
    reason = availability_reason(problem)
    if reason:
        raise AIRerunRefused(f"{NOT_AVAILABLE}: {reason}")
    if rate_limit:
        _take_slot(RERUN_PROBLEM, actor)
    ids = list(
        Submission.objects.filter(exam=exam, problem=problem, kind=Submission.Kind.SUBMIT)
        .order_by("created_at", "id")
        .values_list("pk", flat=True)
    )
    queued = 0
    for submission_id in ids:
        try:
            rerun_ai_review(submission_id, actor, log=False)
        except AIRerunRefused:
            continue
        queued += 1
    skipped = len(ids) - queued
    record(actor, AuditLog.Action.AI_REVIEW_RERUN_PROBLEM, exam, {
        "problem_id": problem.pk, "problem": problem.title, "queued": queued, "skipped": skipped,
    })
    return queued, skipped


# --- The work of the Celery task ------------------------------------------------------

def finish_review(submission_id, run_id, status, assessment=None, raw="", error_message=""):
    """
    Save the result, but only if the review is still pending with this run_id
    (a re-run meanwhile makes this result outdated: it is dropped). Then the
    final score and flag are updated. Returns True if saved.
    """
    with transaction.atomic():
        submission = Submission.objects.select_for_update(of=("self",)).select_related("problem").filter(pk=submission_id).first()
        if submission is None:
            return False
        review = AIReview.objects.select_for_update().filter(
            submission_id=submission_id, run_id=run_id, status=AIReview.Status.PENDING
        ).first()
        if review is None:
            return False
        old_flag = review.flag_reason
        review.clear_result()
        review.flag_reason = old_flag  # apply_review() works out the new one.
        review.status = status
        if assessment is not None:
            review.assessment = assessment.assessment
            review.score = assessment.score
            review.reasoning = assessment.reasoning
            review.issues = list(assessment.issues)
            review.time_complexity = assessment.time_complexity
            review.space_complexity = assessment.space_complexity
            review.code_quality_rating = assessment.code_quality.rating
            review.code_quality_comments = assessment.code_quality.comments
            review.hard_coded_suspected = assessment.hard_coded_suspected
            review.prompt_injection_detected = assessment.prompt_injection_detected
            review.confidence = assessment.confidence
        review.raw_response = cut_raw(raw)
        review.error_message = (error_message or "")[:300]
        review.finished_at = timezone.now()
        review.save()
        apply_review(submission, review)
    return True


def run_ai_review_job(submission_id, run_id, retries_done=0, chat_fn=None):
    """
    The body of the Celery task: ask the AI and save the result. Returns
    "done", "failed", "stale" (nothing to do) or RETRY (a network error or
    timeout, and retries are left: the task retries later).
    Never raises for an AI problem.
    """
    review = (
        AIReview.objects.select_related("submission__problem")
        .filter(submission_id=submission_id, run_id=run_id, status=AIReview.Status.PENDING)
        .first()
    )
    if review is None:
        return "stale"
    submission = review.submission
    config = get_config()
    try:
        assessment, raw = review_code(
            submission.problem,
            submission.get_language_display(),
            submission.code,
            submission.passed_count,
            submission.total_count,
            version=review.prompt_version or config.prompt_version,
            config=config,
            chat_fn=chat_fn,
        )
    except AIError as error:
        if error.retryable and retries_done < AI_MAX_RETRIES:
            return RETRY
        finish_review(submission_id, run_id, AIReview.Status.FAILED, error_message=str(error))
        return "failed"
    except InvalidAIResponse as error:
        logger.warning("Submission %s: invalid AI response (%s)", submission_id, error)
        finish_review(submission_id, run_id, AIReview.Status.FAILED, raw=error.raw, error_message=ERROR_INVALID)
        return "failed"
    except ValueError:
        finish_review(submission_id, run_id, AIReview.Status.FAILED, error_message=ERROR_PROMPT_VERSION)
        return "failed"
    except Exception:
        logger.exception("Submission %s: the AI review failed", submission_id)
        finish_review(submission_id, run_id, AIReview.Status.FAILED, error_message=ERROR_INTERNAL)
        return "failed"
    finish_review(submission_id, run_id, AIReview.Status.DONE, assessment=assessment, raw=raw)
    return "done"

"""
The rules of the teacher side of test results (task 5B). Views only call
these; every change that matters is written to the audit log here, so no
way of making it can skip the log.

- override_score / remove_override   ScoreOverride (the newest active one counts)
- save_submission_feedback / save_attempt_comment
- review_flag                        clear or keep a flag, with a note
- release_results / hide_results     + one results email per student, never twice
- set_student_setting                "Show standings" / "Show AI feedback"

Permission checks (only the test's owner or an admin) are done in the views.
"""
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from core.audit import record
from core.models import AuditLog
from judge.models import Submission
from notifications.emails import queue_email
from notifications.models import EmailLog

from .grading import attempt_result, exam_results
from .models import ExamAttempt, ScoreOverride


class TeacherActionRefused(Exception):
    """The change was not made. The message is shown to the teacher."""


# --- Score overrides -----------------------------------------------------------

def override_score(attempt, entry, new_score, reason, teacher):
    """Save a new override for one problem of one attempt. The original (computed) score is kept with it."""
    problem = entry.problem
    if not 0 <= new_score <= problem.marks:
        raise TeacherActionRefused(f"The score must be between 0 and {problem.marks}.")
    reason = (reason or "").strip()
    if not reason:
        raise TeacherActionRefused("Give a reason for the new score.")
    result = attempt_result(attempt).for_problem(problem.pk)
    original = result.combined if result else 0.0  # The test score with the AI part (Task 6), before overrides.
    override = ScoreOverride.objects.create(
        attempt=attempt, problem=problem, original_score=original, new_score=round(new_score, 2),
        reason=reason, teacher=teacher,
    )
    record(teacher, AuditLog.Action.SCORE_OVERRIDDEN, attempt, {
        "problem_id": problem.pk, "original_score": original, "new_score": override.new_score,
        "previous_override_id": result.override.pk if result and result.override else None,
        "override_id": override.pk, "reason": reason,
    })
    return override


def remove_override(attempt, entry, teacher):
    """The computed score counts again. Returns how many overrides were removed (0 = there was none)."""
    active = ScoreOverride.objects.filter(attempt=attempt, problem=entry.problem, removed_at__isnull=True)
    ids = list(active.values_list("pk", flat=True))
    if not ids:
        return 0
    active.update(removed_at=timezone.now(), removed_by=teacher)
    record(teacher, AuditLog.Action.OVERRIDE_REMOVED, attempt, {
        "problem_id": entry.problem_id, "override_ids": ids,
    })
    return len(ids)


# --- Feedback --------------------------------------------------------------------

def save_submission_feedback(submission, text):
    submission.teacher_feedback = (text or "").strip()
    submission.feedback_updated_at = timezone.now()
    submission.save(update_fields=["teacher_feedback", "feedback_updated_at"])
    return submission


def save_attempt_comment(attempt, text):
    attempt.teacher_comment = (text or "").strip()
    attempt.save(update_fields=["teacher_comment"])
    return attempt


# --- Flags -----------------------------------------------------------------------

def review_flag(attempt, decision, note, teacher):
    """
    Clear or keep the flag, with a short note stored on the attempt.
    Clearing also clears the flag on the attempt's submissions. Nothing else
    happens to the student.
    """
    if decision not in ExamAttempt.FlagDecision.values:
        raise TeacherActionRefused("Choose whether to clear or keep the flag.")
    note = (note or "").strip()
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update().get(pk=attempt.pk)
        attempt.flag_decision = decision
        attempt.flag_note = note
        attempt.flag_reviewed_by = teacher
        attempt.flag_reviewed_at = timezone.now()
        attempt.flagged_for_review = decision == ExamAttempt.FlagDecision.KEPT
        attempt.save(update_fields=[
            "flag_decision", "flag_note", "flag_reviewed_by", "flag_reviewed_at", "flagged_for_review",
        ])
        if decision == ExamAttempt.FlagDecision.CLEARED:
            Submission.objects.filter(user_id=attempt.student_id, exam_id=attempt.exam_id).update(
                flagged_for_review=False
            )
        action = (AuditLog.Action.FLAG_CLEARED if decision == ExamAttempt.FlagDecision.CLEARED
                  else AuditLog.Action.FLAG_KEPT)
        record(teacher, action, attempt, {"note": note, "tab_switches": attempt.tab_switch_count})
    return attempt


# --- Releasing results -------------------------------------------------------------

def _results_subject(exam):
    # One line only: a title with a line break must not break the email header.
    return " ".join(f"Your results for {exam.title}".split())


def release_results(exam, teacher):
    """
    Students see their marks, feedback (and standings if switched on).
    Queues one results email per student who started the test, unless they
    were emailed at an earlier release. Returns the number of emails queued.
    """
    with transaction.atomic():
        exam.results_released = True
        exam.save(update_fields=["results_released"])

        attempts = list(
            exam.attempts.select_related("student").filter(started_at__isnull=False, results_emailed_at__isnull=True)
        )
        results = exam_results(exam, attempts)
        now = timezone.now()
        link = settings.SITE_URL + reverse("student_test", args=[exam.pk])
        queued = 0
        for attempt in attempts:
            # The conditional UPDATE marks each student only once, even if two
            # releases run at the same moment: only the one that marks it emails.
            if not ExamAttempt.objects.filter(pk=attempt.pk, results_emailed_at__isnull=True).update(
                results_emailed_at=now
            ):
                continue
            context = {"student": attempt.student, "exam": exam, "result": results[attempt.pk], "link": link}
            transaction.on_commit(
                lambda email=attempt.student.email, context=context: queue_email(
                    to_email=email,
                    subject=_results_subject(exam),
                    template_name="emails/results_released.txt",
                    context=context,
                    email_type=EmailLog.Type.RESULTS,
                )
            )
            queued += 1
        record(teacher, AuditLog.Action.RESULTS_RELEASED, exam, {"emails_queued": queued})
    return queued


def hide_results(exam, teacher):
    exam.results_released = False
    exam.save(update_fields=["results_released"])
    record(teacher, AuditLog.Action.RESULTS_HIDDEN, exam)


# --- Student settings ----------------------------------------------------------------

STUDENT_SETTINGS = {
    "standings": ("show_standings", AuditLog.Action.STANDINGS_SWITCHED),
    "ai_feedback": ("show_ai_feedback", AuditLog.Action.AI_FEEDBACK_SWITCHED),
}


def set_student_setting(exam, setting, on, teacher):
    """Switch "standings" or "ai_feedback" on or off."""
    if setting not in STUDENT_SETTINGS:
        raise TeacherActionRefused("Unknown setting.")
    field_name, action = STUDENT_SETTINGS[setting]
    setattr(exam, field_name, bool(on))
    exam.save(update_fields=[field_name])
    record(teacher, action, exam, {"on": bool(on)})
    return exam

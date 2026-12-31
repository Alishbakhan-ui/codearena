"""
What a student may see of their own submission. Used by BOTH the HTML page
and the JSON endpoint, so the privacy rule lives in one place.

SECURITY (see problems/models.py): for a hidden test case a student sees ONLY
its number, a "hidden" flag, the verdict and the time. Never the input, the
expected output, the program's output or stderr. A hidden row is built from
those four values only, so nothing else can slip through.

A test case counts as public only if it still exists, is public now, and was
public when it was judged. Everything else is treated as hidden.

DURING THE TEST (Exam.during_test_feedback, UI polish task): until results are
released AND the student's attempt is over, a Submit shows
    full       everything above (as before)
    verdict    the verdict and "passed X of Y", no per-test rows, no times
    submitted  only "Submitted": no verdict, no counts, no compiler output
feedback_level() decides; the page and the JSON both use it. Run results
(public examples and the student's own input) are always shown in full.
Teachers use other views and always see everything.

AI JUDGE (Task 6, student_ai_feedback): a student sees the AI's reasoning and
issues for a Submit ONLY once results are released, their attempt is over AND
the teacher switched "AI feedback" on for the test. Never the AI score, its
confidence, the raw answer or the prompt details.
"""
from django.urls import reverse

from judge.constants import Verdict
from problems.models import Exam

from .models import ExamAttempt

# Text sent in JSON is cut to this length (the page shows the first 200 characters).
JSON_TEXT_LIMIT = 10_000

SYSTEM_ERROR_MESSAGE = "System error, not your fault, please submit again."
RESULT_LATER_MESSAGE = "Submitted. Your result will be visible when your teacher releases the results."

FEEDBACK_FULL = Exam.DuringTestFeedback.FULL
FEEDBACK_VERDICT = Exam.DuringTestFeedback.VERDICT
FEEDBACK_SUBMITTED = Exam.DuringTestFeedback.SUBMITTED


def attempt_feedback_level(attempt, now=None):
    """How much of a Submit this attempt's student sees right now: "full", "verdict" or "submitted"."""
    exam = attempt.exam
    level = exam.during_test_feedback or FEEDBACK_FULL
    if level not in (FEEDBACK_VERDICT, FEEDBACK_SUBMITTED):
        return FEEDBACK_FULL
    if exam.results_released and attempt.state(now) == "finished":
        return FEEDBACK_FULL
    return level


def feedback_level(submission, attempt=None):
    """
    feedback level of one of the student's own submissions. Runs, and
    submissions outside a test, are always "full". attempt: the student's
    attempt at the submission's test, if the caller already has it.
    """
    if submission.kind != submission.Kind.SUBMIT or not submission.exam_id:
        return FEEDBACK_FULL
    if attempt is None:
        attempt = (
            ExamAttempt.objects.select_related("exam")
            .filter(student_id=submission.user_id, exam_id=submission.exam_id)
            .first()
        )
    if attempt is None:
        # No attempt (should not happen for a test Submit): use the test's setting as it is.
        level = submission.exam.during_test_feedback
        return level if level in (FEEDBACK_VERDICT, FEEDBACK_SUBMITTED) else FEEDBACK_FULL
    return attempt_feedback_level(attempt)


def student_ai_feedback(submission, attempt):
    """
    None: show nothing about the AI. {"available": False}: show "AI review not
    available". {"available": True, "reasoning", "issues"}: show these words.
    attempt: the student's attempt at the submission's test (or None).
    """
    from attempts.grading import review_of

    if attempt is None or submission.kind != submission.Kind.SUBMIT or not submission.exam_id:
        return None
    if attempt.exam_id != submission.exam_id or attempt.student_id != submission.user_id:
        return None
    exam = attempt.exam
    if not (exam.results_released and exam.show_ai_feedback and attempt.state() == "finished"):
        return None
    review = review_of(submission)
    if review is None or not review.is_done:
        return {"available": False}
    issues = [str(issue) for issue in (review.issues or [])][:10]
    return {"available": True, "reasoning": review.reasoning, "issues": issues}


def student_result_rows(submission):
    """One dict per result, in judging order. Hidden rows have no text fields at all."""
    rows = []
    number = 0
    for result in submission.results.select_related("test_case"):
        if result.is_custom_input:
            rows.append({
                "number": None,
                "custom": True,
                "hidden": False,
                "verdict": result.verdict,
                "time_ms": result.time_ms,
                "memory_kb": result.memory_kb,
                "input": submission.custom_input,  # The student's own input.
                "expected": None,
                "output": result.actual_output,
                "stderr": result.stderr,
            })
            continue

        number += 1
        case = result.test_case
        is_public = case is not None and not case.is_hidden and not result.is_hidden
        if not is_public:
            rows.append({
                "number": number,
                "custom": False,
                "hidden": True,
                "verdict": result.verdict,
                "time_ms": result.time_ms,
            })
            continue
        rows.append({
            "number": number,
            "custom": False,
            "hidden": False,
            "verdict": result.verdict,
            "time_ms": result.time_ms,
            "memory_kb": result.memory_kb,
            "input": case.input_data,
            "expected": case.expected_output,
            "output": result.actual_output,
            "stderr": result.stderr,
        })
    return rows


def _cut(text):
    """(text cut to JSON_TEXT_LIMIT, full length)."""
    text = text or ""
    return text[:JSON_TEXT_LIMIT], len(text)


def is_internal_error(submission):
    return submission.status == submission.Status.INTERNAL_ERROR or submission.verdict == Verdict.INTERNAL_ERROR


def submission_status_data(submission, level=None):
    """
    The JSON for the results panel. No score: marks are shown only after results are released.
    level: feedback_level(submission) (worked out here if not given). Below "full",
    the fields the student may not see are left out or emptied ON THE SERVER.
    """
    if level is None:
        level = feedback_level(submission)
    data = _full_status_data(submission)
    data["visibility"] = str(level)
    if level == FEEDBACK_VERDICT:
        # The verdict and "passed X of Y" only: no per-test rows, no times or memory.
        data.update({"results": [], "max_time_ms": None, "max_memory_kb": None})
    elif level == FEEDBACK_SUBMITTED:
        # Only "Submitted". A system error is still shown: it is not a verdict on the
        # student's code, and it tells them to submit again (it does not count).
        internal_error = data["internal_error"]
        data.update({
            "status": data["status"] if internal_error or not submission.is_done else submission.Status.FINISHED,
            "status_display": data["status_display"] if internal_error or not submission.is_done else "Submitted",
            "verdict": Verdict.INTERNAL_ERROR if internal_error else "",
            "verdict_display": "",
            "message": SYSTEM_ERROR_MESSAGE if internal_error else RESULT_LATER_MESSAGE,
            "passed": None,
            "total": None,
            "max_time_ms": None,
            "max_memory_kb": None,
            "compile_output": "",
            "compile_output_length": 0,
            "results": [],
        })
    return data


def _full_status_data(submission):
    results = []
    for row in student_result_rows(submission):
        item = {key: row[key] for key in ("number", "custom", "hidden", "verdict", "time_ms")}
        if not row["hidden"]:
            item["memory_kb"] = row["memory_kb"]  # Public and custom rows only, like the texts.
            for key in ("input", "expected", "output", "stderr"):
                if row[key] is None:
                    item[key] = None
                else:
                    item[key], item[key + "_length"] = _cut(row[key])
        results.append(item)

    compile_output, compile_length = _cut(submission.compile_output)
    internal_error = is_internal_error(submission)
    return {
        "id": submission.pk,
        "kind": submission.kind,
        "kind_display": "Run" if submission.kind == submission.Kind.RUN else "Submit",
        "auto_submitted": submission.auto_submitted,
        "language_display": submission.get_language_display(),
        "status": submission.status,
        "status_display": submission.get_status_display(),
        "done": submission.is_done,
        "verdict": submission.verdict,
        "verdict_display": submission.get_verdict_display() if submission.verdict else "",
        "internal_error": internal_error,
        "message": SYSTEM_ERROR_MESSAGE if internal_error else "",
        "passed": submission.passed_count,
        "total": submission.total_count,
        "max_time_ms": submission.max_time_ms,
        "time_limit_ms": submission.problem.time_limit_ms,
        "max_memory_kb": submission.max_memory_kb,
        "memory_limit_mb": submission.problem.memory_limit_mb,
        "compile_output": compile_output,
        "compile_output_length": compile_length,
        "results": results,
        "created_at": submission.created_at.isoformat(),
        "page_url": reverse("student_submission", args=[submission.pk]),
    }

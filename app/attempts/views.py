"""
Student pages: join a test, my tests, the test page, the solve page, and the
small JSON endpoints used by the solve page (Run/Submit, results, autosave,
tab switches).

Every view is for students only (role_required) and only ever loads the
student's OWN attempt or submission; anything else is a 404. Every rule
(time left, allowed language, submission limit) is checked on the server in
services.py, not only hidden in the browser.

SECURITY: hidden test cases are never sent to a student. Submission results
go through results.py, which strips everything but number, verdict and time
from hidden rows.
"""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.models import User
from accounts.permissions import role_required
from judge.models import Submission
from judge.services import RunRateLimited, SubmissionRefused
from judge.student_words import verdict_words_for_problem
from core.platform import is_language_enabled
from core.timefmt import format_datetime
from problems.constants import LANGUAGES
from problems.models import ExamProblem

from .autosubmit import FinalSubmitRefused, final_submit
from .forms import DraftForm, JoinForm, StudentCodeForm
from .grading import attempt_result, exam_results, standings
from .models import ExamAttempt, TabSwitchEvent
from .results import (
    FEEDBACK_FULL,
    FEEDBACK_SUBMITTED,
    attempt_feedback_level,
    feedback_level,
    is_internal_error,
    student_ai_feedback,
    student_result_rows,
    submission_status_data,
)
from .services import (
    AttemptClosed,
    InvalidEventType,
    JoinRefused,
    attempt_marks,
    best_submissions,
    finish_attempt,
    join_exam,
    record_integrity_event,
    save_draft,
    start_attempt,
    submissions_used,
    submit_code,
)

student_only = role_required(User.Role.STUDENT)


def _get_attempt(request, exam_pk):
    """The student's own attempt at this test, or 404."""
    return get_object_or_404(ExamAttempt.objects.select_related("exam"), student=request.user, exam_id=exam_pk)


def _get_entry(attempt, problem_pk):
    """The problem, only if it is part of the attempt's test (else 404)."""
    return get_object_or_404(ExamProblem.objects.select_related("problem"), exam=attempt.exam, problem_id=problem_pk)


def _json_error(message, status, **extra):
    return JsonResponse({"error": message, **extra}, status=status)


def _first_error(form):
    for errors in form.errors.values():
        if errors:
            return errors[0]
    return "Invalid request."


def _timer_context(attempt):
    now = timezone.now()
    return {
        "state": attempt.state(now),
        "deadline": attempt.deadline,
        "server_now": now,
    }


# --- Join a test -------------------------------------------------------------

@student_only
def join(request):
    # ?code=... only fills in the box (the dashboard's "Join" link for an assigned
    # test without a password). Joining still goes through join_exam() and all its checks.
    initial = {"access_code": request.GET.get("code", "")[:20]}
    form = JoinForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            attempt, created = join_exam(
                request.user, form.cleaned_data["access_code"], form.cleaned_data["password"]
            )
        except JoinRefused as error:
            form.add_error(None, str(error))
        else:
            exam = attempt.exam
            state = attempt.state()
            if not created:
                messages.info(request, f'You already joined "{exam.title}".')
            elif state == "upcoming":
                opens = format_datetime(exam.opens_at)
                messages.success(
                    request,
                    f'You joined "{exam.title}". It has not started yet: it opens on {opens}. '
                    "It is listed under Your tests on your dashboard.",
                )
            else:
                messages.success(request, f'You joined "{exam.title}". Press Start test when you are ready.')
            return redirect("student_test", exam_pk=exam.pk)
    return render(request, "student/join.html", {"form": form})


# --- My tests ----------------------------------------------------------------

STATE_ORDER = {"running": 0, "ready": 1, "upcoming": 2, "finished": 3, "missed": 4}


@student_only
def my_tests(request):
    now = timezone.now()
    attempts = list(ExamAttempt.objects.filter(student=request.user).select_related("exam"))
    for attempt in attempts:
        attempt.current_state = attempt.state(now)
        if attempt.current_state == "finished" and attempt.exam.results_released:
            attempt.marks, attempt.out_of = attempt_marks(attempt)
    attempts.sort(key=lambda a: (STATE_ORDER[a.current_state], a.exam.opens_at))
    return render(request, "student/my_tests.html", {"attempts": attempts})


# --- Test page ---------------------------------------------------------------

@student_only
def test_page(request, exam_pk):
    attempt = _get_attempt(request, exam_pk)
    exam = attempt.exam
    context = {"attempt": attempt, "exam": exam, **_timer_context(attempt)}

    if attempt.started_at is not None:
        # "full", "verdict" or "submitted" (attempts/results.py): with "submitted"
        # the page must not tell Solved from Tried, so no verdict reaches it.
        level = attempt_feedback_level(attempt)
        context["feedback_level"] = level
        best = best_submissions(attempt) if level != FEEDBACK_SUBMITTED else {}
        in_progress = set(
            Submission.objects.filter(
                user=request.user, exam=exam, status__in=[Submission.Status.QUEUED, Submission.Status.RUNNING]
            ).values_list("problem_id", flat=True)
        )
        rows = []
        for entry in exam.exam_problems.select_related("problem"):
            row = {
                "entry": entry,
                "problem": entry.problem,
                "best": best.get(entry.problem_id),
                "judging": entry.problem_id in in_progress,
                "used": submissions_used(attempt, entry.problem),
            }
            row["status"] = _problem_status(row, level)
            rows.append(row)
        context["rows"] = rows
        context["solved_count"] = sum(1 for row in rows if row["status"] == "solved")
        if context["state"] == "finished" and exam.results_released:
            context.update(_released_results(attempt, rows))
    else:
        context["problem_count"] = exam.exam_problems.count()
    return render(request, "student/test.html", context)


def _problem_status(row, level):
    """One word for a problem row: solved / tried / submitted / judging / not_started."""
    if row["judging"]:
        return "judging"
    if level == FEEDBACK_SUBMITTED:
        return "submitted" if row["used"] else "not_started"
    best = row["best"]
    if best is None:
        return "not_started"
    return "solved" if best.verdict == "AC" else "tried"


def _released_results(attempt, rows):
    """
    What a student sees once results are released: the score per problem, the
    total, the teacher's feedback and (if the teacher switched it on) the
    standings. Only scores and the teacher's own words: no test case data.
    """
    exam = attempt.exam
    result = attempt_result(attempt)
    for row in rows:
        row["result"] = result.for_problem(row["problem"].pk)
    feedback = (
        Submission.objects.filter(user_id=attempt.student_id, exam=exam)
        .exclude(teacher_feedback="")
        .select_related("problem")
        .order_by("created_at")
    )
    context = {
        "result": result,
        "marks": result.total,
        "out_of": result.out_of,
        "feedback_submissions": feedback,
        "released": True,
    }
    if exam.show_standings:
        context["standings"] = standings(exam_results(exam))
    if exam.show_ai_feedback:
        # The AI judge's words on the submission that counts, per problem (attempts/results.py decides).
        context["ai_feedback_items"] = [
            {"problem": item.problem, "submission": item.counted_submission,
             "feedback": student_ai_feedback(item.counted_submission, attempt)}
            for item in result.problems
            if item.counted_submission is not None
        ]
    return context


@student_only
@require_POST
def start(request, exam_pk):
    attempt = _get_attempt(request, exam_pk)
    # The integrity notice checkbox (student/test.html). Without it the server refuses to start.
    accepted = request.POST.get("accept_rules") in ("1", "on", "yes", "true")
    try:
        start_attempt(attempt, accepted_rules=accepted)
    except JoinRefused as error:
        messages.error(request, str(error))
    return redirect("student_test", exam_pk=exam_pk)


@student_only
@require_POST
def finish(request, exam_pk):
    attempt = finish_attempt(_get_attempt(request, exam_pk))
    if attempt.submitted_at is not None:
        messages.success(request, "You finished the test. Your submissions are saved.")
    return redirect("student_test", exam_pk=exam_pk)


# The "kind" sent by student.js -> (event type, how a tab switch was noticed).
# "hidden" / "blur" are the tab switch kinds the page has always sent.
INTEGRITY_KINDS = {
    TabSwitchEvent.Kind.HIDDEN: (TabSwitchEvent.EventType.TAB_SWITCH, TabSwitchEvent.Kind.HIDDEN),
    TabSwitchEvent.Kind.BLUR: (TabSwitchEvent.EventType.TAB_SWITCH, TabSwitchEvent.Kind.BLUR),
    TabSwitchEvent.EventType.TAB_SWITCH: (TabSwitchEvent.EventType.TAB_SWITCH, TabSwitchEvent.Kind.HIDDEN),
    TabSwitchEvent.EventType.PASTE_ATTEMPT: (TabSwitchEvent.EventType.PASTE_ATTEMPT, ""),
    TabSwitchEvent.EventType.FULLSCREEN_EXIT: (TabSwitchEvent.EventType.FULLSCREEN_EXIT, ""),
}


@student_only
@require_POST
def tab_switch(request, exam_pk):
    """Integrity events (JSON): tab switches, blocked paste attempts, fullscreen exits."""
    attempt = _get_attempt(request, exam_pk)
    kind = request.POST.get("kind", "")
    if kind not in INTEGRITY_KINDS:
        return _json_error("Unknown event kind.", 400)
    if not attempt.is_running():
        return _json_error("This test is not running.", 409)
    event_type, detail = INTEGRITY_KINDS[kind]
    try:
        attempt = record_integrity_event(attempt, event_type, detail)
    except InvalidEventType:
        return _json_error("Unknown event kind.", 400)
    return JsonResponse({"count": attempt.tab_switch_count, "flagged": attempt.flagged_for_review})


# --- Solve page --------------------------------------------------------------

def _editor_data(attempt, problem):
    """Per allowed language: starter code and the latest draft (JSON for the editor script)."""
    names = dict(LANGUAGES)
    starters = {starter.language: starter.code for starter in problem.starter_codes.all()}
    drafts = {draft.language: draft for draft in attempt.code_drafts.filter(problem=problem)}
    languages = []
    # Languages the admin turned off are not offered (the server refuses them too).
    # If all of the test's languages are off, they stay listed so the page still works.
    offered = [code for code in attempt.exam.allowed_languages if is_language_enabled(code)]
    for code in offered or attempt.exam.allowed_languages:
        if code not in names:
            continue
        draft = drafts.get(code)
        languages.append({
            "code": code,
            "name": names[code],
            "starter": starters.get(code, ""),
            "draft": draft.code if draft else None,
            "draft_saved_ms": int(draft.updated_at.timestamp() * 1000) if draft else None,
        })
    # Open the language the student used last, else the first allowed one.
    latest = max(drafts.values(), key=lambda d: d.updated_at, default=None)
    codes = [language["code"] for language in languages]
    initial = latest.language if latest and latest.language in codes else (
        codes[0] if codes else ""
    )
    return {"languages": languages, "initial": initial}


@student_only
@never_cache
def solve(request, exam_pk, problem_pk):
    attempt = _get_attempt(request, exam_pk)
    if attempt.started_at is None:
        messages.info(request, "Start the test first.")
        return redirect("student_test", exam_pk=exam_pk)
    entry = _get_entry(attempt, problem_pk)
    problem = entry.problem
    exam = attempt.exam

    latest = Submission.objects.filter(user=request.user, exam=exam, problem=problem).first()
    context = {
        "attempt": attempt,
        "exam": exam,
        "entry": entry,
        "problem": problem,
        # SECURITY: public test cases only.
        "public_cases": problem.test_cases.filter(is_hidden=False),
        "editor": _editor_data(attempt, problem),
        "can_work": attempt.can_work(),
        "used": submissions_used(attempt, problem),
        "latest_submission": latest,
        "entries": exam.exam_problems.select_related("problem"),
        # Verdicts in words for the results panel (static/js/student.js), same table as the pages.
        "verdict_words": verdict_words_for_problem(problem),
        **_timer_context(attempt),
    }
    return render(request, "student/solve.html", context)


@student_only
@require_POST
def submit(request, exam_pk, problem_pk):
    """Run or Submit (JSON). The result is fetched later from submission_status."""
    attempt = _get_attempt(request, exam_pk)
    problem = _get_entry(attempt, problem_pk).problem
    form = StudentCodeForm(request.POST, languages=attempt.exam.allowed_languages)
    if not form.is_valid():
        return _json_error(_first_error(form), 400)
    try:
        submission = submit_code(
            attempt, problem, form.cleaned_data["language"], form.cleaned_data["code"],
            form.cleaned_data["kind"], form.cleaned_data["custom_input"],
        )
    except AttemptClosed as error:
        return _json_error(str(error), 403, time_up=True)
    except RunRateLimited as error:
        # Too many Runs: nothing was created. student.js shows the message next to the buttons.
        response = _json_error(str(error), 429, rate_limited=True, retry_after=error.retry_after)
        response["Retry-After"] = str(error.retry_after)
        return response
    except SubmissionRefused as error:
        return _json_error(str(error), 409)
    return JsonResponse({
        "id": submission.pk,
        "status_url": reverse("student_submission_status", args=[submission.pk]),
        "used": submissions_used(attempt, problem),
        "max": attempt.exam.max_submissions_per_problem,
    }, status=201)


@student_only
@require_POST
def final_submit_view(request, exam_pk, problem_pk):
    """
    The solve page's ONE final submit when the countdown reaches 0:00 (JSON).
    Any code in the request is IGNORED: the server submits the latest draft
    saved before the end (attempts/autosubmit.py). Accepted only right after
    the end. The server auto-submit a few seconds later is the real guarantee.
    """
    attempt = _get_attempt(request, exam_pk)
    problem = _get_entry(attempt, problem_pk).problem
    try:
        submission, message = final_submit(attempt, problem)
    except FinalSubmitRefused as error:
        return _json_error(str(error), 409)
    data = {"submitted": submission is not None, "message": message}
    if submission is not None:
        data.update({
            "id": submission.pk,
            "status_url": reverse("student_submission_status", args=[submission.pk]),
            "used": submissions_used(attempt, problem),
        })
    return JsonResponse(data, status=201 if submission is not None else 200)


@student_only
@require_POST
def draft_save(request, exam_pk, problem_pk):
    """Autosave (JSON)."""
    attempt = _get_attempt(request, exam_pk)
    problem = _get_entry(attempt, problem_pk).problem
    form = DraftForm(request.POST, languages=attempt.exam.allowed_languages)
    if not form.is_valid():
        return _json_error(_first_error(form), 400)
    try:
        draft = save_draft(attempt, problem, form.cleaned_data["language"], form.cleaned_data["code"])
    except AttemptClosed as error:
        return _json_error(str(error), 403, time_up=True)
    except SubmissionRefused as error:
        return _json_error(str(error), 400)
    return JsonResponse({"saved": True, "saved_ms": int(draft.updated_at.timestamp() * 1000)})


# --- The student's own submissions ---------------------------------------------

def _own_submission(request, pk):
    """Only the student's own submissions; any other id is a 404 (no hint that it exists)."""
    return get_object_or_404(
        Submission.objects.select_related("problem", "exam"), pk=pk, user=request.user
    )


@student_only
@require_GET
@never_cache
def submission_status(request, pk):
    return JsonResponse(submission_status_data(_own_submission(request, pk)))


@student_only
def submission_page(request, pk):
    submission = _own_submission(request, pk)
    # Below "full" (the test's "During the test" setting), the per-test rows are
    # not even built for the page: the template cannot show what it does not get.
    level = feedback_level(submission)
    context = {
        "submission": submission,
        "feedback_level": level,
        "rows": student_result_rows(submission) if level == FEEDBACK_FULL else [],
        "internal_error": is_internal_error(submission),
    }
    # The teacher's feedback, only once results are released and the attempt is over.
    if submission.exam_id and submission.exam.results_released and submission.teacher_feedback:
        attempt = ExamAttempt.objects.filter(student=request.user, exam_id=submission.exam_id).first()
        context["show_feedback"] = attempt is not None and attempt.state() == "finished"
    # The AI judge's words (Task 6): released + attempt over + "AI feedback" on (attempts/results.py).
    if submission.exam_id and submission.exam.results_released and submission.exam.show_ai_feedback:
        attempt = (
            ExamAttempt.objects.select_related("exam")
            .filter(student=request.user, exam_id=submission.exam_id)
            .first()
        )
        context["ai_feedback"] = student_ai_feedback(submission, attempt)
    return render(request, "student/submission.html", context)

"""
Teacher pages for the results of a test (task 5B), under /teacher/tests/<id>/:

    results/            grid + analytics tabs, release / hide, student settings
    results/csv/        download
    attempts/<id>/      one student's work: submissions, tab switches, drafts,
                        overrides, overall comment, flag review

SECURITY
- Only the test's owner (the teacher who created it) or an admin: students
  are stopped by teacher_or_admin, other teachers by get_own_exam() (403).
- Attempts and problems are always looked up INSIDE the test, so an id from
  another test is a 404, never a way in.
- Every change is a POST with CSRF; the rules and the audit log live in
  teacher_services.py and judge/rejudge.py.
- These pages may show hidden test details; none of this reaches students.
"""
import csv
from collections import defaultdict

from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from judge.ai_review import AIRerunRefused, availability_reason, rerun_ai_for_problem
from judge.models import Submission
from judge.rejudge import rejudge_problem
from problems.exam_views import get_own_exam
from problems.models import ExamProblem
from problems.views import teacher_or_admin

from .grading import attempt_result, exam_analytics, exam_results
from .models import CodeDraft, ExamAttempt, ScoreOverride, TabSwitchEvent
from .teacher_forms import AttemptCommentForm, FlagReviewForm, ScoreOverrideForm
from .teacher_services import (
    TeacherActionRefused,
    hide_results,
    override_score,
    release_results,
    remove_override,
    review_flag,
    save_attempt_comment,
    set_student_setting,
)

# ExamAttempt.state() -> (label, badge class) in the results grid.
STATUS = {
    "running": ("In progress", "ca-badge-accent"),
    "finished": ("Finished", "ca-badge-muted"),
}
NOT_STARTED = ("Not started", "ca-badge-info")

# Excel reads a CSV as UTF-8 only when it starts with this byte order mark.
UTF8_BOM = chr(0xFEFF)
# A cell starting with one of these would run as a formula in a spreadsheet.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _get_attempt(exam, attempt_pk):
    return get_object_or_404(ExamAttempt.objects.select_related("student", "exam"), pk=attempt_pk, exam=exam)


def _get_entry(exam, problem_pk):
    return get_object_or_404(ExamProblem.objects.select_related("problem"), exam=exam, problem_id=problem_pk)


def attempt_url(exam, attempt):
    return reverse("exam_attempt_detail", args=[exam.pk, attempt.pk])


def _redirect_back(request, fallback):
    """Back to the page the form was on ("next"), only if it is a page of this site."""
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                  require_https=request.is_secure()):
        return redirect(target)
    return redirect(fallback)


def _first_error(form):
    for errors in form.errors.values():
        if errors:
            return errors[0]
    return "Check the form and try again."


def _with_event_counts(attempts):
    """
    Integrity event counts per kind. Tab switches use tab_switch_count (the
    number the flag rule uses); the other kinds are counted from the events.
    """
    return attempts.annotate(
        paste_attempt_count=Count(
            "tab_switches", filter=Q(tab_switches__event_type=TabSwitchEvent.EventType.PASTE_ATTEMPT)
        ),
        fullscreen_exit_count=Count(
            "tab_switches", filter=Q(tab_switches__event_type=TabSwitchEvent.EventType.FULLSCREEN_EXIT)
        ),
    )


def _result_rows(exam):
    """(problem entries, a row per attempt sorted by name, the AttemptResults) for the grid, CSV and analytics."""
    entries = list(exam.exam_problems.select_related("problem"))
    attempts = list(_with_event_counts(exam.attempts.select_related("student")))
    results = exam_results(exam, attempts, entries)
    now = timezone.now()
    rows = []
    for attempt in attempts:
        state = attempt.state(now)
        label, badge = STATUS.get(state, NOT_STARTED)
        rows.append({
            "attempt": attempt,
            "student": attempt.student,
            "result": results[attempt.pk],
            "state": state,
            "status_label": label,
            "status_badge": badge,
        })
    rows.sort(key=lambda row: row["student"].display_name.lower())
    return entries, rows, results


# --- Results page --------------------------------------------------------------

@teacher_or_admin
def exam_results_page(request, pk):
    exam = get_own_exam(request, pk)
    entries, rows, results = _result_rows(exam)
    analytics = exam_analytics(entries, results)

    sort = request.GET.get("sort", "name")
    if sort not in ("name", "total"):
        sort = "name"
    flagged_only = request.GET.get("flagged") == "1"
    shown = [row for row in rows if row["attempt"].flagged_for_review] if flagged_only else list(rows)
    if sort == "total":
        shown.sort(key=lambda row: (-row["result"].total, row["student"].display_name.lower()))

    submit_counts = {item["problem"].pk: item["attempts"] for item in analytics["problems"]}
    context = {
        "exam": exam,
        "entries": entries,
        "rows": shown,
        "sort": sort,
        "flagged_only": flagged_only,
        "stats": {
            "joined": len(rows),
            "started": sum(1 for row in rows if row["attempt"].started_at is not None),
            "finished": sum(1 for row in rows if row["state"] == "finished"),
            "average": analytics["average"],
            "out_of": analytics["out_of"],
            "flagged": sum(1 for row in rows if row["attempt"].flagged_for_review),
        },
        "analytics": analytics,
        "rejudge_items": [
            {"entry": entry, "problem": entry.problem, "submits": submit_counts.get(entry.problem_id, 0),
             "ai_blocker": availability_reason(entry.problem)}
            for entry in entries
        ],
    }
    return render(request, "problems/exam_results.html", context)


def _csv_safe(value):
    """Text a spreadsheet would run as a formula is prefixed with ' (CSV injection)."""
    text = str(value)
    return "'" + text if text.startswith(FORMULA_STARTS) else text


def _score(value):
    return f"{round(value, 2):g}"


@teacher_or_admin
def exam_results_csv(request, pk):
    exam = get_own_exam(request, pk)
    entries, rows, _ = _result_rows(exam)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="test-{exam.pk}-results.csv"'
    response.write(UTF8_BOM)
    writer = csv.writer(response)
    writer.writerow(
        ["Name", "Email"]
        + [_csv_safe(f"{index}. {entry.problem.title} (/{entry.problem.marks})")
           for index, entry in enumerate(entries, 1)]
        + ["Total", "Tab switches", "Paste attempts", "Fullscreen exits", "Flagged"]
    )
    for row in rows:
        result = row["result"]
        writer.writerow(
            [_csv_safe(row["student"].display_name), _csv_safe(row["student"].email)]
            + [_score(problem.final) for problem in result.problems]
            + [_score(result.total), row["attempt"].tab_switch_count, row["attempt"].paste_attempt_count,
               row["attempt"].fullscreen_exit_count, "yes" if row["attempt"].flagged_for_review else "no"]
        )
    return response


# --- Release, hide, student settings, rejudge a problem ----------------------------

@teacher_or_admin
@require_POST
def exam_results_release(request, pk):
    exam = get_own_exam(request, pk)
    action = request.POST.get("action")
    if action == "release":
        queued = release_results(exam, request.user)
        messages.success(
            request,
            f"Results released. {queued} results email{'s' if queued != 1 else ''} queued "
            "(students who were emailed before are not emailed again).",
        )
    elif action == "hide":
        hide_results(exam, request.user)
        messages.success(request, "Results hidden. Students no longer see their marks, feedback or standings.")
    else:
        messages.error(request, "Unknown action.")
    return redirect("exam_results", pk=exam.pk)


@teacher_or_admin
@require_POST
def exam_results_settings(request, pk):
    exam = get_own_exam(request, pk)
    setting = request.POST.get("setting", "")
    on = request.POST.get("value") == "on"
    try:
        set_student_setting(exam, setting, on, request.user)
    except TeacherActionRefused as error:
        messages.error(request, str(error))
    else:
        names = {"standings": "Standings", "ai_feedback": "AI feedback"}
        messages.success(request, f"{names[setting]} {'shown to' if on else 'hidden from'} students.")
    return redirect("exam_results", pk=exam.pk)


@teacher_or_admin
@require_POST
def exam_rejudge_problem(request, pk, problem_pk):
    exam = get_own_exam(request, pk)
    entry = _get_entry(exam, problem_pk)
    queued, skipped = rejudge_problem(exam, entry.problem, request.user)
    text = f'{queued} submission{"s" if queued != 1 else ""} of "{entry.problem.title}" queued for rejudging.'
    if skipped:
        verb = "was" if skipped == 1 else "were"
        text += f" {skipped} {verb} being judged right now and {verb} skipped."
    messages.success(request, text)
    return redirect("exam_results", pk=exam.pk)


@teacher_or_admin
@require_POST
def exam_ai_rerun_problem(request, pk, problem_pk):
    """Re-run the AI review of every Submit of one problem in this test (owner or admin; audited)."""
    exam = get_own_exam(request, pk)
    entry = _get_entry(exam, problem_pk)
    try:
        queued, skipped = rerun_ai_for_problem(exam, entry.problem, request.user, rate_limit=True)
    except AIRerunRefused as error:  # Also AIRerunRateLimited.
        messages.error(request, str(error))
    else:
        text = f'AI review queued for {queued} submission{"s" if queued != 1 else ""} of "{entry.problem.title}".'
        if skipped:
            text += f" {skipped} skipped (being judged or AI-reviewed right now, or not judged)."
        messages.success(request, text)
    return redirect("exam_results", pk=exam.pk)


# --- One student's attempt -----------------------------------------------------------

def _normalized(code):
    return "\n".join(line.rstrip() for line in (code or "").strip().splitlines())


@teacher_or_admin
def exam_attempt_detail(request, pk, attempt_pk):
    exam = get_own_exam(request, pk)
    attempt = _get_attempt(exam, attempt_pk)
    result = attempt_result(attempt)

    # Every run and submit of the student in this test, oldest first.
    by_problem = defaultdict(list)
    for submission in (
        Submission.objects.filter(exam=exam, user_id=attempt.student_id)
        .select_related("ai_review")
        .defer("code", "compile_output", "custom_input", "ai_review__raw_response")
        .order_by("created_at", "id")
    ):
        by_problem[submission.problem_id].append(submission)

    # A draft counts as submitted if a Submit of the same problem and language has the same code.
    submitted_code = {
        (problem_id, language, _normalized(code))
        for problem_id, language, code in Submission.objects.filter(
            exam=exam, user_id=attempt.student_id, kind=Submission.Kind.SUBMIT
        ).values_list("problem_id", "language", "code")
    }
    drafts = defaultdict(list)
    for draft in CodeDraft.objects.filter(attempt=attempt).order_by("language"):
        draft.is_submitted = (draft.problem_id, draft.language, _normalized(draft.code)) in submitted_code
        drafts[draft.problem_id].append(draft)

    overrides = defaultdict(list)
    for override in ScoreOverride.objects.filter(attempt=attempt).select_related("teacher", "removed_by"):
        overrides[override.problem_id].append(override)

    sections = []
    for problem_result in result.problems:
        problem_id = problem_result.problem.pk
        counted = problem_result.counted_submission
        submissions = by_problem.get(problem_id, [])
        for submission in submissions:
            submission.scored = problem_result.score_of(submission.pk)
            submission.is_counted = counted is not None and submission.pk == counted.pk
        problem_drafts = drafts.get(problem_id, [])
        sections.append({
            "result": problem_result,
            "submissions": submissions,
            "drafts": [draft for draft in problem_drafts if not draft.is_submitted],
            "submitted_draft_count": sum(1 for draft in problem_drafts if draft.is_submitted),
            "overrides": overrides.get(problem_id, []),
            "override_form": ScoreOverrideForm(marks=problem_result.marks, auto_id=f"id_override_{problem_id}_%s"),
        })

    context = {
        "exam": exam,
        "attempt": attempt,
        "student": attempt.student,
        "state": attempt.state(),
        "result": result,
        "sections": sections,
        "tab_switches": attempt.tab_switches.all(),
        "event_counts": {
            "tab_switch": attempt.tab_switch_count,
            "paste_attempt": attempt.tab_switches.filter(
                event_type=TabSwitchEvent.EventType.PASTE_ATTEMPT).count(),
            "fullscreen_exit": attempt.tab_switches.filter(
                event_type=TabSwitchEvent.EventType.FULLSCREEN_EXIT).count(),
        },
        "comment_form": AttemptCommentForm(initial={"comment": attempt.teacher_comment}),
        "flag_form": FlagReviewForm(initial={"note": attempt.flag_note}),
    }
    return render(request, "problems/exam_attempt.html", context)


@teacher_or_admin
@require_POST
def exam_score_override(request, pk, attempt_pk, problem_pk):
    exam = get_own_exam(request, pk)
    attempt = _get_attempt(exam, attempt_pk)
    entry = _get_entry(exam, problem_pk)
    form = ScoreOverrideForm(request.POST, marks=entry.problem.marks)
    if not form.is_valid():
        messages.error(request, f"Score not changed: {_first_error(form)}")
    else:
        try:
            override = override_score(attempt, entry, form.cleaned_data["new_score"], form.cleaned_data["reason"],
                                      request.user)
        except TeacherActionRefused as error:
            messages.error(request, f"Score not changed: {error}")
        else:
            messages.success(
                request,
                f'Score for "{entry.problem.title}" set to {override.new_score:g} '
                f"(computed: {override.original_score:g}).",
            )
    return _redirect_back(request, attempt_url(exam, attempt))


@teacher_or_admin
@require_POST
def exam_score_override_remove(request, pk, attempt_pk, problem_pk):
    exam = get_own_exam(request, pk)
    attempt = _get_attempt(exam, attempt_pk)
    entry = _get_entry(exam, problem_pk)
    if remove_override(attempt, entry, request.user):
        messages.success(request, f'Override removed. The computed score for "{entry.problem.title}" counts again.')
    else:
        messages.info(request, "There was no override to remove.")
    return _redirect_back(request, attempt_url(exam, attempt))


@teacher_or_admin
@require_POST
def exam_attempt_comment(request, pk, attempt_pk):
    exam = get_own_exam(request, pk)
    attempt = _get_attempt(exam, attempt_pk)
    form = AttemptCommentForm(request.POST)
    if form.is_valid():
        save_attempt_comment(attempt, form.cleaned_data["comment"])
        messages.success(request, "Comment saved.")
    else:
        messages.error(request, f"Comment not saved: {_first_error(form)}")
    return redirect(attempt_url(exam, attempt))


@teacher_or_admin
@require_POST
def exam_attempt_flag(request, pk, attempt_pk):
    exam = get_own_exam(request, pk)
    attempt = _get_attempt(exam, attempt_pk)
    form = FlagReviewForm(request.POST)
    if not form.is_valid():
        messages.error(request, f"Flag not changed: {_first_error(form)}")
    else:
        try:
            attempt = review_flag(attempt, form.cleaned_data["decision"], form.cleaned_data["note"], request.user)
        except TeacherActionRefused as error:
            messages.error(request, str(error))
        else:
            kept = attempt.flag_decision == ExamAttempt.FlagDecision.KEPT
            messages.success(request, f"Flag {'kept' if kept else 'cleared'}. Nothing changes for the student.")
    return redirect(attempt_url(exam, attempt))

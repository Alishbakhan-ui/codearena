"""
Teacher pages for submissions: trying the judge on a problem, and the
teacher view of one submission.

These pages are for teachers and admins only (checked on the server), so they
may show hidden test case details. Who may open a submission:
- the user who made it (a teacher's own tries),
- the owner of the test it belongs to (task 5B), and admins.
Only the test's owner or an admin may rejudge it or write feedback on it.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from attempts.grading import attempt_result, review_of
from attempts.models import ExamAttempt, ScoreOverride
from attempts.teacher_forms import ScoreOverrideForm, SubmissionFeedbackForm
from attempts.teacher_services import save_submission_feedback
from problems.models import Problem
from problems.views import render_problem_detail, teacher_or_admin

from .ai_review import AIRerunRefused, rerun_ai_review, skip_reason
from .forms import TryCodeForm
from .models import Submission
from .rejudge import rejudge_submission
from .services import RunRateLimited, SubmissionRefused, create_submission


@teacher_or_admin
@require_POST
def try_code(request, pk):
    # Any teacher may try any problem (they can all view every problem).
    problem = get_object_or_404(Problem, pk=pk)
    form = TryCodeForm(request.POST)
    if form.is_valid():
        try:
            submission = create_submission(
                user=request.user,
                problem=problem,
                language=form.cleaned_data["language"],
                code=form.cleaned_data["code"],
                kind=form.cleaned_data["kind"],
                custom_input=form.cleaned_data["custom_input"],
            )
        except RunRateLimited as error:
            # Too many Runs: nothing was created. Shown next to the Run button
            # (problems/problem_detail.html), with status 429.
            form.rate_limit_message = str(error)
            response = render_problem_detail(request, problem, try_form=form)
            response.status_code = 429
            response["Retry-After"] = str(error.retry_after)
            return response
        except SubmissionRefused as error:
            form.add_error(None, str(error))
        else:
            return redirect("teacher_submission_detail", pk=submission.pk)
    return render_problem_detail(request, problem, try_form=form)


def manages_exam_of(submission, user):
    """Is this a submission in a test that this user owns (or is the user an admin)?"""
    return submission.exam_id is not None and submission.exam.can_edit(user)


def _get_submission(request, pk, manage=False):
    """
    The submission, or 403. manage=False: its author, the test's owner or an
    admin may see it. manage=True: only the test's owner or an admin.
    """
    submission = get_object_or_404(Submission.objects.select_related("problem", "user", "exam"), pk=pk)
    if manages_exam_of(submission, request.user):
        return submission
    if not manage and (submission.user_id == request.user.pk or request.user.role == User.Role.ADMIN):
        return submission
    raise PermissionDenied


def _exam_context(request, submission):
    """Extra parts of the page for the owner of the submission's test."""
    exam = submission.exam
    attempt = (
        ExamAttempt.objects.select_related("student", "exam")
        .filter(student_id=submission.user_id, exam=exam)
        .first()
    )
    problem_result = attempt_result(attempt).for_problem(submission.problem_id) if attempt else None
    context = {
        "manage_exam": True,
        "exam": exam,
        "attempt": attempt,
        "problem_result": problem_result,
        "scored": problem_result.score_of(submission.pk) if problem_result else None,
        "is_counted": bool(problem_result and problem_result.counted_submission
                           and problem_result.counted_submission.pk == submission.pk),
        "judge_history": submission.judge_history.all(),
        "feedback_form": SubmissionFeedbackForm(initial={"feedback": submission.teacher_feedback}),
        "can_rejudge": submission.kind == Submission.Kind.SUBMIT and submission.is_done,
        "next_url": request.get_full_path(),
        # AI judge (Task 6): its review of this Submit, and whether it can be re-run now.
        "ai_review": review_of(submission) if submission.kind == Submission.Kind.SUBMIT else None,
        "ai_rerun_blocker": _ai_rerun_blocker(submission),
    }
    if attempt and problem_result:
        context["override_form"] = ScoreOverrideForm(marks=problem_result.marks)
        context["override_history"] = (
            ScoreOverride.objects.filter(attempt=attempt, problem_id=submission.problem_id)
            .select_related("teacher", "removed_by")
        )
    return context


def _ai_rerun_blocker(submission):
    """Why "Re-run AI review" is off for this submission, or "" (it can be pressed)."""
    if submission.kind != Submission.Kind.SUBMIT:
        return "Runs are not reviewed by the AI."
    if not submission.is_done:
        return "Wait until judging has finished."
    return skip_reason(submission)


@teacher_or_admin
def teacher_submission_detail(request, pk):
    submission = _get_submission(request, pk)
    context = {
        "submission": submission,
        "results": submission.results.select_related("test_case"),
    }
    if manages_exam_of(submission, request.user):
        context.update(_exam_context(request, submission))
    return render(request, "judge/submission_detail.html", context)


@teacher_or_admin
@require_POST
def teacher_submission_rejudge(request, pk):
    submission = _get_submission(request, pk, manage=True)
    if submission.kind != Submission.Kind.SUBMIT:
        messages.error(request, "Runs are not scored, so they are not rejudged.")
    elif rejudge_submission(submission.pk, request.user):
        messages.success(request, "1 submission queued for rejudging. The earlier result is kept in its history.")
    else:
        messages.error(request, "This submission is being judged right now. Rejudge it once it has finished.")
    return redirect("teacher_submission_detail", pk=submission.pk)


@teacher_or_admin
@require_POST
def teacher_submission_ai_rerun(request, pk):
    """Re-run the AI review of one Submit: the test's owner or an admin only (audited)."""
    submission = _get_submission(request, pk, manage=True)
    try:
        rerun_ai_review(submission.pk, request.user, rate_limit=True)
    except AIRerunRefused as error:  # Also AIRerunRateLimited and "already running".
        messages.error(request, str(error))
    else:
        messages.success(request, "AI review queued. Refresh this page in a little while to see it.")
    return redirect("teacher_submission_detail", pk=submission.pk)


@teacher_or_admin
@require_POST
def teacher_submission_feedback(request, pk):
    submission = _get_submission(request, pk, manage=True)
    form = SubmissionFeedbackForm(request.POST)
    if form.is_valid():
        save_submission_feedback(submission, form.cleaned_data["feedback"])
        messages.success(request, "Feedback saved. The student sees it after you release the results.")
    else:
        messages.error(request, "Feedback not saved: it is too long (at most 5,000 characters).")
    return redirect("teacher_submission_detail", pk=submission.pk)

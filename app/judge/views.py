"""
Teacher pages to try the judge on a problem before the student pages exist.

These pages are for teachers and admins only (checked on the server), so they
may show hidden test case details.
"""
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from problems.models import Problem
from problems.views import render_problem_detail, teacher_or_admin

from .forms import TryCodeForm
from .models import Submission
from .services import SubmissionRefused, create_submission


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
        except SubmissionRefused as error:
            form.add_error(None, str(error))
        else:
            return redirect("teacher_submission_detail", pk=submission.pk)
    return render_problem_detail(request, problem, try_form=form)


@teacher_or_admin
def teacher_submission_detail(request, pk):
    submission = get_object_or_404(Submission.objects.select_related("problem", "user"), pk=pk)
    # Teachers see their own tries; admins see all.
    if submission.user_id != request.user.pk and request.user.role != User.Role.ADMIN:
        raise PermissionDenied
    context = {
        "submission": submission,
        "results": submission.results.select_related("test_case"),
    }
    return render(request, "judge/submission_detail.html", context)

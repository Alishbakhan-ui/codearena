"""
Teacher pages for the question bank (/teacher/problems/).

Every view checks the role on the server with role_required. Every view that
changes a problem also checks ownership with get_editable_problem():
teachers can view all problems but edit only their own; admins can edit all.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.models import User
from accounts.permissions import role_required
from core.platform import problem_form_defaults

from judge.ai_testcases import helper_context, is_running, latest_request
from judge.forms import TryCodeForm
from judge.models import Submission

from .constants import MIN_HIDDEN_TEST_CASES, MIN_PUBLIC_TEST_CASES, Difficulty, Language
from .forms import ProblemForm, ReferenceSolutionForm, StarterCodeForm, TestCaseForm, TestCaseUploadForm
from .models import Problem, ReferenceSolution, StarterCode, TestCase
from .services import add_test_cases, mark_reference_check_outdated, next_test_case_order, run_reference_check

teacher_or_admin = role_required(User.Role.TEACHER, User.Role.ADMIN)

# Changing one of these settings makes an old reference check result useless.
JUDGING_FIELDS = {"time_limit_ms", "memory_limit_mb", "comparison_mode", "float_tolerance"}


def get_editable_problem(request, pk):
    """The problem, or HTTP 403 if this user may not edit it."""
    problem = get_object_or_404(Problem, pk=pk)
    if not problem.can_edit(request.user):
        raise PermissionDenied
    return problem


def _detail_url(problem, section=""):
    url = reverse("problem_detail", args=[problem.pk])
    return f"{url}#{section}" if section else url


def _reference_check_changed(request, problem):
    """Clear an old reference check result and tell the teacher."""
    if mark_reference_check_outdated(problem):
        messages.warning(request, "The reference check result was cleared. Run it again before publishing.")


# --- Question bank -------------------------------------------------------------

@teacher_or_admin
def problem_list(request):
    problems = Problem.objects.select_related("created_by").annotate(
        public_count=Count("test_cases", filter=Q(test_cases__is_hidden=False)),
        hidden_count=Count("test_cases", filter=Q(test_cases__is_hidden=True)),
    )

    status = request.GET.get("status", "")
    if status in Problem.Status.values:
        problems = problems.filter(status=status)
    difficulty = request.GET.get("difficulty", "")
    if difficulty in Difficulty.values:
        problems = problems.filter(difficulty=difficulty)

    context = {
        "rows": [(problem, problem.can_edit(request.user)) for problem in problems],
        "statuses": Problem.Status.choices,
        "difficulties": Difficulty.choices,
        "selected_status": status,
        "selected_difficulty": difficulty,
    }
    return render(request, "problems/problem_list.html", context)


@teacher_or_admin
def problem_create(request):
    # A new problem starts with the admin's default limits (/manage/settings/).
    form = ProblemForm(request.POST or None, initial=problem_form_defaults())
    if request.method == "POST" and form.is_valid():
        problem = form.save(commit=False)
        problem.created_by = request.user
        problem.save()
        messages.success(request, f'Created "{problem.title}". Now add test cases and a reference solution.')
        return redirect(_detail_url(problem))
    return render(request, "problems/problem_form.html", {"form": form, "title": "New problem"})


@teacher_or_admin
def problem_edit(request, pk):
    problem = get_editable_problem(request, pk)
    title = f"Edit: {problem.title}"
    form = ProblemForm(request.POST or None, instance=problem)
    if request.method == "POST" and form.is_valid():
        problem = form.save(commit=False)
        # Save only the fields that were edited, so a reference check that
        # finishes in the background meanwhile is not overwritten.
        problem.save(update_fields=[*form.changed_data, "updated_at"])
        if JUDGING_FIELDS & set(form.changed_data):
            _reference_check_changed(request, problem)
        messages.success(request, "Problem saved.")
        return redirect(_detail_url(problem))
    return render(request, "problems/problem_form.html", {"form": form, "title": title, "problem": problem})


def _try_code_initial(problem, reference):
    """Start the "Try code" box with the reference solution, or else the Python starter code."""
    if reference is not None:
        return {"language": reference.language, "code": reference.code}
    starter = problem.starter_codes.filter(language=Language.PYTHON).first()
    return {"language": Language.PYTHON, "code": starter.code if starter else ""}


def render_problem_detail(request, problem, upload_form=None, starter_form=None, reference_form=None,
                          try_form=None):
    """The detail page. Forms with errors can be passed in to show their messages."""
    reference = getattr(problem, "reference_solution", None)
    public_count, hidden_count = problem.count_test_cases()

    test_case_warnings = []
    if public_count < MIN_PUBLIC_TEST_CASES:
        test_case_warnings.append(
            f"Only {public_count} public test case(s). At least {MIN_PUBLIC_TEST_CASES} are needed to publish."
        )
    if hidden_count < MIN_HIDDEN_TEST_CASES:
        test_case_warnings.append(
            f"Only {hidden_count} hidden test case(s). At least {MIN_HIDDEN_TEST_CASES} are needed to publish."
        )

    can_edit = problem.can_edit(request.user)
    context = {
        "problem": problem,
        "can_edit": can_edit,
        "test_cases": problem.test_cases.all(),
        "public_count": public_count,
        "hidden_count": hidden_count,
        "test_case_warnings": test_case_warnings,
        "publish_blockers": problem.publish_blockers(),
        "starter_codes": problem.starter_codes.all(),
        "reference_solution": reference,
        "upload_form": upload_form or TestCaseUploadForm(),
        "starter_form": starter_form or StarterCodeForm(problem=problem),
        "reference_form": reference_form or ReferenceSolutionForm(instance=reference),
        "reference_check_running": reference_check_running(problem),
        "try_form": try_form or TryCodeForm(initial=_try_code_initial(problem, reference)),
        "recent_tries": Submission.objects.filter(problem=problem, user=request.user).prefetch_related("results")[:5],
        # "Suggest test cases with AI" (Task 6): owner or admin only.
        **helper_context(problem, can_edit),
    }
    return render(request, "problems/problem_detail.html", context)


@teacher_or_admin
def problem_detail(request, pk):
    problem = get_object_or_404(Problem.objects.select_related("created_by"), pk=pk)
    return render_problem_detail(request, problem)


def reference_check_running(problem):
    # While a check runs, its report holds a run_id (see services.run_reference_check).
    return "run_id" in (problem.reference_check_report or {})


@teacher_or_admin
@require_GET
@never_cache
def problem_status(request, pk):
    """
    The background jobs of the problem page, for static/js/codearena.js, which
    polls this while the page shows them running and reloads once when one has
    finished. The problem's owner or an admin only (get_editable_problem: 403).
    SECURITY: two true/false flags only, never any test case data, input or output.
    """
    problem = get_editable_problem(request, pk)
    reference = reference_check_running(problem)
    ai_cases = is_running(latest_request(problem))
    return JsonResponse({
        "reference_check_running": reference,
        "ai_test_cases_running": ai_cases,
        "running": reference or ai_cases,
    })


# --- Workflow buttons ----------------------------------------------------------

@teacher_or_admin
@require_POST
def problem_publish(request, pk):
    problem = get_editable_problem(request, pk)
    blockers = problem.publish_blockers()
    if blockers:
        messages.error(request, "This problem cannot be published yet. " + " ".join(blockers))
    else:
        problem.status = Problem.Status.PUBLISHED
        problem.save(update_fields=["status", "updated_at"])
        messages.success(request, "Problem published. It can now be added to tests.")
    return redirect(_detail_url(problem))


@teacher_or_admin
@require_POST
def problem_archive(request, pk):
    problem = get_editable_problem(request, pk)
    problem.status = Problem.Status.ARCHIVED
    problem.save(update_fields=["status", "updated_at"])
    messages.success(request, "Problem archived. It can no longer be added to new tests.")
    return redirect(_detail_url(problem))


@teacher_or_admin
@require_POST
def problem_reference_check(request, pk):
    problem = get_editable_problem(request, pk)
    message = run_reference_check(problem)  # Starts a Celery task and returns at once.
    messages.info(request, f"Reference check: {message}")
    return redirect(_detail_url(problem, "reference-solution"))


# --- Test cases ----------------------------------------------------------------

@teacher_or_admin
def test_case_create(request, pk):
    problem = get_editable_problem(request, pk)
    form = TestCaseForm(request.POST or None, initial={"order": next_test_case_order(problem)})
    if request.method == "POST" and form.is_valid():
        test_case = form.save(commit=False)
        test_case.problem = problem
        test_case.save()
        _reference_check_changed(request, problem)
        messages.success(request, "Test case added.")
        return redirect(_detail_url(problem, "test-cases"))
    context = {"form": form, "problem": problem, "title": "Add test case"}
    return render(request, "problems/test_case_form.html", context)


@teacher_or_admin
def test_case_edit(request, pk, case_pk):
    problem = get_editable_problem(request, pk)
    test_case = get_object_or_404(TestCase, pk=case_pk, problem=problem)
    form = TestCaseForm(request.POST or None, instance=test_case)
    if request.method == "POST" and form.is_valid():
        form.save()
        if form.has_changed():
            _reference_check_changed(request, problem)
        messages.success(request, "Test case saved.")
        return redirect(_detail_url(problem, "test-cases"))
    context = {"form": form, "problem": problem, "title": f"Edit test case #{test_case.order}"}
    return render(request, "problems/test_case_form.html", context)


@teacher_or_admin
@require_POST
def test_case_delete(request, pk, case_pk):
    problem = get_editable_problem(request, pk)
    test_case = get_object_or_404(TestCase, pk=case_pk, problem=problem)
    test_case.delete()
    _reference_check_changed(request, problem)
    messages.success(request, "Test case deleted.")
    return redirect(_detail_url(problem, "test-cases"))


@teacher_or_admin
@require_POST
def test_case_upload(request, pk):
    problem = get_editable_problem(request, pk)
    form = TestCaseUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "The file was not uploaded. See the errors in the Test cases section.")
        return render_problem_detail(request, problem, upload_form=form)

    add_test_cases(problem, form.test_cases, replace_existing=form.cleaned_data["replace_existing"])
    action = "Replaced all test cases with" if form.cleaned_data["replace_existing"] else "Added"
    messages.success(request, f"{action} {len(form.test_cases)} test case(s) from the file.")
    _reference_check_changed(request, problem)
    return redirect(_detail_url(problem, "test-cases"))


# --- Starter code and reference solution ---------------------------------------

@teacher_or_admin
@require_POST
def starter_code_save(request, pk):
    problem = get_editable_problem(request, pk)
    form = StarterCodeForm(request.POST, problem=problem)
    if not form.is_valid():
        return render_problem_detail(request, problem, starter_form=form)

    for language in form.fields:
        code = form.cleaned_data[language]
        if code.strip():
            StarterCode.objects.update_or_create(problem=problem, language=language, defaults={"code": code})
        else:
            StarterCode.objects.filter(problem=problem, language=language).delete()
    messages.success(request, "Starter code saved.")
    return redirect(_detail_url(problem, "starter-code"))


@teacher_or_admin
@require_POST
def reference_solution_save(request, pk):
    problem = get_editable_problem(request, pk)
    reference = getattr(problem, "reference_solution", None) or ReferenceSolution(problem=problem)
    form = ReferenceSolutionForm(request.POST, instance=reference)
    if not form.is_valid():
        return render_problem_detail(request, problem, reference_form=form)

    form.save()
    if form.has_changed():
        _reference_check_changed(request, problem)
    messages.success(request, "Reference solution saved.")
    return redirect(_detail_url(problem, "reference-solution"))

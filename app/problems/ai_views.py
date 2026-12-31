"""
The AI test case helper on a problem's Test cases tab (Task 6, item 7).
Only the problem's owner or an admin (get_editable_problem: 403 otherwise).
Every change is a POST with CSRF. See judge/ai_testcases.py for the rules.
"""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from judge.ai_testcases import AIHelperRefused, add_suggestions, start_suggestions
from judge.models import AITestCaseRequest

from .views import _detail_url, _reference_check_changed, get_editable_problem, teacher_or_admin


def _row_numbers(values):
    numbers = set()
    for value in values:
        try:
            numbers.add(int(value))
        except (TypeError, ValueError):
            continue
    return numbers


@teacher_or_admin
@require_POST
def problem_ai_test_cases(request, pk):
    problem = get_editable_problem(request, pk)
    try:
        start_suggestions(problem, request.user)
    except AIHelperRefused as error:
        messages.error(request, str(error))
    else:
        messages.info(request, "The AI is suggesting test cases and the reference solution is running them. "
                               "This page refreshes until they are ready. Nothing is saved until you add them.")
    return redirect(_detail_url(problem, "test-cases"))


@teacher_or_admin
@require_POST
def problem_ai_test_cases_add(request, pk, request_pk):
    problem = get_editable_problem(request, pk)
    item = get_object_or_404(AITestCaseRequest, pk=request_pk, problem=problem)
    selected = _row_numbers(request.POST.getlist("add"))
    hidden = {number for number in range(len(item.ready)) if request.POST.get(f"hidden_{number}")}
    try:
        cases = add_suggestions(item, selected, hidden, request.user)
    except AIHelperRefused as error:
        messages.error(request, str(error))
    else:
        count = len(cases)
        messages.success(request, f"Added {count} test case{'s' if count != 1 else ''} (weight 1).")
        _reference_check_changed(request, problem)
    return redirect(_detail_url(problem, "test-cases"))

"""
Hidden test cases must never reach a student: not in a page, a response or an error.

Every page and response a student can reach is checked for the unique strings
of the hidden test cases. When new student pages are added (the solve page,
submission results, history), add their URLs to STUDENT_PAGES.
"""
import pytest
from django.urls import reverse

from judge.models import Submission
from judge.models import TestResult as Result
from tests.conftest import HIDDEN_INPUT, HIDDEN_OUTPUT


def hidden_strings():
    return [HIDDEN_INPUT, HIDDEN_OUTPUT]


@pytest.fixture
def student_submission(student, problem, exam):
    """A finished submission whose results include the hidden cases' real output."""
    submission = Submission.objects.create(
        user=student, problem=problem, exam=exam, language="python", code="print(1)",
        status=Submission.Status.FINISHED, verdict="WA", passed_count=2, total_count=10,
    )
    for case in problem.test_cases.all():
        Result.objects.create(
            submission=submission, test_case=case, is_hidden=case.is_hidden, verdict="WA",
            actual_output=case.expected_output, stderr=case.input_data,
        )
    return submission


def student_pages(problem, exam):
    # Add the solve page and the student's submission pages here when they exist.
    return [reverse("student_home")]


def assert_clean(response, where):
    text = response.content.decode("utf-8", errors="replace")
    for secret in hidden_strings():
        assert secret not in text, f"Hidden test data leaked into {where}"


def test_student_pages_do_not_contain_hidden_data(login, student, problem, exam, student_submission):
    client = login(student)
    for page in student_pages(problem, exam):
        response = client.get(page)
        assert response.status_code == 200, page
        assert_clean(response, page)


def test_teacher_pages_are_closed_to_students_and_their_error_pages_are_clean(login, student, problem):
    """A student who guesses a teacher URL gets a 403 page that holds no test data."""
    client = login(student)
    for page in [
        reverse("problem_detail", args=[problem.pk]),
        reverse("problem_edit", args=[problem.pk]),
    ]:
        response = client.get(page)
        assert response.status_code == 403
        assert_clean(response, page)


def test_students_cannot_post_test_cases(login, student, problem):
    client = login(student)
    before = problem.test_cases.count()
    response = client.post(
        reverse("test_case_create", args=[problem.pk]), {"input_data": "x", "expected_output": "y"}
    )
    assert response.status_code == 403
    assert problem.test_cases.count() == before


def test_teacher_can_see_hidden_cases(login, teacher, problem):
    """Control: the check above is meaningful because the teacher page does show them."""
    response = login(teacher).get(reverse("problem_detail", args=[problem.pk]))
    text = response.content.decode()
    assert HIDDEN_INPUT in text or HIDDEN_OUTPUT in text


def test_hidden_flag_is_the_default_for_new_test_cases(problem):
    from problems.models import TestCase as Case

    assert Case.objects.create(problem=problem, input_data="1", expected_output="1").is_hidden is True

"""
Hidden test cases must never reach a student: not in a page, a JSON response or an error.

Every page and response a student can reach is checked for the unique strings of
the hidden test cases (conftest.HIDDEN_INPUT / HIDDEN_OUTPUT). The student pages are
checked in the most generous setting: the student has a started attempt and full
feedback during the test, and again after the teacher has released the results.
When a new student page is added, add its URL to student_pages().
"""
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from attempts.models import ExamAttempt
from judge.models import Submission
from judge.models import TestResult as Result
from tests.conftest import HIDDEN_INPUT, HIDDEN_OUTPUT


def hidden_strings():
    return [HIDDEN_INPUT, HIDDEN_OUTPUT]


@pytest.fixture
def running_attempt(student, exam):
    """The student has joined and started the test, with the most feedback allowed."""
    exam.is_published = True
    exam.during_test_feedback = exam.DuringTestFeedback.FULL
    exam.save()
    now = timezone.now()
    return ExamAttempt.objects.create(
        student=student, exam=exam, started_at=now, ends_at=now + timedelta(hours=1),
    )


@pytest.fixture
def student_submission(student, problem, exam, running_attempt):
    """A finished submission whose stored results hold the hidden cases' real input and output."""
    submission = Submission.objects.create(
        user=student, problem=problem, exam=exam, language="python", code="print(1)",
        kind=Submission.Kind.SUBMIT, status=Submission.Status.FINISHED, verdict="WA",
        passed_count=2, total_count=10, test_score=20.0,
    )
    for case in problem.test_cases.all():
        Result.objects.create(
            submission=submission, test_case=case, is_hidden=case.is_hidden, verdict="WA",
            actual_output=case.expected_output + " " + case.input_data,
            stderr="Traceback ... " + case.input_data + " expected " + case.expected_output,
        )
    return submission


def student_pages(problem, exam, submission):
    return [
        reverse("student_home"),
        reverse("student_tests"),
        reverse("student_test", args=[exam.pk]),
        reverse("student_solve", args=[exam.pk, problem.pk]),
        reverse("student_submission", args=[submission.pk]),
        reverse("student_submission_status", args=[submission.pk]),
    ]


def assert_clean(response, where):
    text = response.content.decode("utf-8", errors="replace")
    for secret in hidden_strings():
        assert secret not in text, f"Hidden test data leaked into {where}"


def test_student_pages_do_not_contain_hidden_data_during_the_test(
    login, student, problem, exam, student_submission
):
    client = login(student)
    for page in student_pages(problem, exam, student_submission):
        response = client.get(page)
        assert response.status_code == 200, page
        assert_clean(response, page)


def test_student_pages_do_not_contain_hidden_data_after_results_are_released(
    login, student, problem, exam, student_submission
):
    exam.results_released = True
    exam.show_standings = True
    exam.save()
    client = login(student)
    for page in student_pages(problem, exam, student_submission):
        response = client.get(page)
        assert response.status_code == 200, page
        assert_clean(response, page)


def test_the_submission_page_does_show_the_public_cases(login, student, problem, exam, student_submission):
    """Control: the check above is meaningful, because public test data is shown to the student."""
    page = login(student).get(reverse("student_submission", args=[student_submission.pk]))
    text = page.content.decode()
    assert "PUBLIC_INPUT_1b2c3d" in text or "PUBLIC_OUTPUT_4e5f6a" in text


def test_another_student_cannot_open_the_submission(login, other_student, student_submission):
    client = login(other_student)
    for name in ("student_submission", "student_submission_status"):
        response = client.get(reverse(name, args=[student_submission.pk]))
        assert response.status_code in (403, 404)
        assert_clean(response, name)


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
    """Control: the checks above are meaningful because the teacher page does show them."""
    response = login(teacher).get(reverse("problem_detail", args=[problem.pk]))
    text = response.content.decode()
    assert HIDDEN_INPUT in text or HIDDEN_OUTPUT in text


def test_hidden_flag_is_the_default_for_new_test_cases(problem):
    from problems.models import TestCase as Case

    assert Case.objects.create(problem=problem, input_data="1", expected_output="1").is_hidden is True

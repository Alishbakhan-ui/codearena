"""Who may open which page. Roles are checked on the server (accounts/permissions.py)."""
import pytest
from django.urls import reverse

from judge.models import Submission


@pytest.fixture
def teacher_submission(teacher, problem):
    return Submission.objects.create(user=teacher, problem=problem, language="python", code="print(1)")


@pytest.fixture
def student_submission(student, problem, exam):
    return Submission.objects.create(
        user=student, problem=problem, exam=exam, language="python", code="print('student code')"
    )


def url(name, *args):
    return reverse(name, args=args)


def teacher_pages(problem, exam):
    return [
        url("teacher_home"),
        url("problem_list"),
        url("problem_create"),
        url("problem_detail", problem.pk),
        url("problem_edit", problem.pk),
        url("exam_list"),
        url("exam_create"),
        url("exam_detail", exam.pk),
    ]


ADMIN_PAGES = [url("manage_home"), url("user_list"), url("user_create")]


class TestAnonymous:
    def test_is_sent_to_login_everywhere(self, client, problem, exam):
        for page in teacher_pages(problem, exam) + [url("student_home")]:
            response = client.get(page)
            assert response.status_code == 302, page
            assert "/login" in response["Location"], page

    def test_admin_pages_use_the_admin_login(self, client):
        for page in ADMIN_PAGES:
            response = client.get(page)
            assert response.status_code == 302
            assert "/admin-login" in response["Location"]


class TestStudent:
    def test_cannot_open_teacher_pages(self, login, student, problem, exam):
        client = login(student)
        for page in teacher_pages(problem, exam):
            assert client.get(page).status_code == 403, page

    def test_cannot_open_admin_pages(self, login, student):
        client = login(student)
        for page in ADMIN_PAGES:
            assert client.get(page).status_code == 403, page

    def test_can_open_own_home(self, login, student):
        assert login(student).get(url("student_home")).status_code == 200

    def test_cannot_post_to_teacher_actions(self, login, student, problem, exam):
        client = login(student)
        posts = [
            url("problem_publish", problem.pk),
            url("problem_archive", problem.pk),
            url("problem_reference_check", problem.pk),
            url("exam_regenerate_code", exam.pk),
            url("try_code", problem.pk),
        ]
        for page in posts:
            assert client.post(page, {}).status_code == 403, page

    def test_cannot_open_own_submission_through_teacher_page(self, login, student, student_submission):
        response = login(student).get(url("teacher_submission_detail", student_submission.pk))
        assert response.status_code == 403

    def test_cannot_open_another_students_submission(self, login, other_student, student_submission):
        response = login(other_student).get(url("teacher_submission_detail", student_submission.pk))
        assert response.status_code == 403

    def test_cannot_delete_users(self, login, student, other_student):
        response = login(student).post(url("user_delete", other_student.pk))
        assert response.status_code == 403
        other_student.refresh_from_db()  # Still exists.


class TestTeacher:
    def test_can_open_teacher_pages(self, login, teacher, problem, exam):
        client = login(teacher)
        for page in teacher_pages(problem, exam):
            assert client.get(page).status_code == 200, page

    def test_cannot_open_admin_pages(self, login, teacher):
        client = login(teacher)
        for page in ADMIN_PAGES:
            assert client.get(page).status_code == 403, page

    def test_cannot_open_student_home(self, login, teacher):
        assert login(teacher).get(url("student_home")).status_code == 403

    def test_cannot_see_another_teachers_submission(self, login, other_teacher, teacher_submission):
        response = login(other_teacher).get(url("teacher_submission_detail", teacher_submission.pk))
        assert response.status_code == 403

    def test_can_see_own_submission(self, login, teacher, teacher_submission):
        response = login(teacher).get(url("teacher_submission_detail", teacher_submission.pk))
        assert response.status_code == 200

    def test_cannot_open_another_teachers_exam(self, login, other_teacher, exam):
        response = login(other_teacher).get(url("exam_detail", exam.pk))
        assert response.status_code in (403, 404)


class TestAdmin:
    def test_can_open_admin_pages(self, login, admin):
        client = login(admin)
        for page in ADMIN_PAGES:
            assert client.get(page).status_code == 200, page

    def test_can_see_any_submission(self, login, admin, teacher_submission, student_submission):
        client = login(admin)
        assert client.get(url("teacher_submission_detail", teacher_submission.pk)).status_code == 200
        assert client.get(url("teacher_submission_detail", student_submission.pk)).status_code == 200

    def test_cannot_open_student_home(self, login, admin):
        assert login(admin).get(url("student_home")).status_code == 403

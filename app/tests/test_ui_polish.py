"""
UI polish task: date validation, assigned tests on the student dashboard, the
"During the test, students see" setting (enforced on the server, pages and
JSON), the 12-hour time format, and the on/off switches of the results page.
"""
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.template import Context, Template
from django.test import Client
from django.urls import reverse
from django.utils import formats, timezone

from attempts.models import ExamAttempt
from attempts.notices import karachi_time
from core.templatetags.datetimes import ca_datetime, ca_time
from core.timefmt import format_datetime, to_local
from judge.models import Submission
from judge.models import TestResult as Result
from problems.forms import ExamForm
from problems.models import Exam
from tests.conftest import HIDDEN_INPUT, HIDDEN_OUTPUT, PUBLIC_INPUT

# 18:30 UTC = 11:30 PM in Pakistan (UTC+5), a Wednesday.
EVENING = datetime(2026, 12, 30, 18, 30, tzinfo=dt_timezone.utc)
PUBLIC_RUN_OUTPUT = "PUBLIC_RUN_OUTPUT_5a6b7c"


# --- Helpers -------------------------------------------------------------------

def exam_form_data(problem, **changes):
    data = {
        "title": "Midterm",
        "description": "",
        "opens_at": "2026-12-30T10:00",
        "closes_at": "2026-12-30T12:00",
        "duration_minutes": "60",
        "allowed_languages": ["python"],
        "max_submissions_per_problem": "10",
        "during_test_feedback": "full",
        "scoring_mode": "partial",
        "counted_submission": "best",
        "wrong_attempt_penalty": "0",
        f"problem_{problem.pk}": "on",
        f"order_{problem.pk}": "1",
    }
    data.update(changes)
    return data


def html_of(response):
    return response.content.decode("utf-8", errors="replace")


def publish(exam, **changes):
    exam.is_published = True
    for name, value in changes.items():
        setattr(exam, name, value)
    exam.save()
    return exam


def start(student, exam, finished=False):
    now = timezone.now()
    return ExamAttempt.objects.create(
        student=student, exam=exam, started_at=now - timedelta(minutes=5), ends_at=now + timedelta(hours=1),
        submitted_at=now if finished else None,
    )


def make_submit(student, problem, exam, kind=Submission.Kind.SUBMIT):
    """A finished Wrong Answer: public cases pass (with a known output), hidden cases fail."""
    submission = Submission.objects.create(
        user=student, problem=problem, exam=exam, language="python", code="print(1)", kind=kind,
        status=Submission.Status.FINISHED, verdict="WA", passed_count=2, total_count=10, max_time_ms=123,
    )
    for case in problem.test_cases.all():
        Result.objects.create(
            submission=submission, test_case=case, is_hidden=case.is_hidden,
            verdict="WA" if case.is_hidden else "AC",
            actual_output=case.expected_output if case.is_hidden else PUBLIC_RUN_OUTPUT,
            stderr=case.input_data if case.is_hidden else "",
        )
    return submission


def status_json(client, submission):
    response = client.get(reverse("student_submission_status", args=[submission.pk]))
    assert response.status_code == 200
    return response.json()


# --- 2. Dates -------------------------------------------------------------------

class TestDateValidation:
    def test_a_valid_test_is_accepted(self, db, problem):
        form = ExamForm(exam_form_data(problem))
        assert form.is_valid(), form.errors

    def test_six_digit_year_is_refused_with_a_clear_message(self, db, problem):
        form = ExamForm(exam_form_data(problem, opens_at="232222-01-01T10:00"))
        assert not form.is_valid()
        assert "4-digit year" in " ".join(form.errors["opens_at"])

    def test_year_outside_the_range_is_refused(self, db, problem):
        form = ExamForm(exam_form_data(problem, opens_at="2999-01-01T10:00", closes_at="2999-01-01T12:00"))
        assert not form.is_valid()
        assert "between 2020 and 2100" in " ".join(form.errors["opens_at"])
        assert "between 2020 and 2100" in " ".join(form.errors["closes_at"])

    def test_closing_before_opening_is_refused(self, db, problem):
        form = ExamForm(exam_form_data(problem, closes_at="2026-12-30T09:00"))
        assert not form.is_valid()
        assert "after the opening time" in " ".join(form.errors["closes_at"])

    def test_duration_longer_than_the_window_is_refused(self, db, problem):
        form = ExamForm(exam_form_data(problem, duration_minutes="180"))
        assert not form.is_valid()
        message = " ".join(form.errors["duration_minutes"])
        assert "180 minutes" in message and "120 minutes" in message

    def test_inputs_limit_the_browser_to_four_digit_years(self, db):
        html = str(ExamForm()["opens_at"]) + str(ExamForm()["closes_at"])
        assert html.count('min="2020-01-01T00:00"') == 2
        assert html.count('max="2100-12-31T23:59"') == 2

    def test_the_server_refuses_a_six_digit_year_from_the_page(self, login, teacher, problem):
        response = login(teacher).post(reverse("exam_create"), exam_form_data(problem, opens_at="232222-01-01T10:00"))
        assert response.status_code == 200  # The form again, with the error.
        assert not Exam.objects.filter(title="Midterm").exists()
        assert "4-digit year" in html_of(response)

    def test_audit_log_dates_have_a_range(self, login, admin):
        response = login(admin).get(reverse("manage_audit"), {"date_from": "23222-01-01"})
        assert response.status_code == 200
        assert 'min="2020-01-01"' in html_of(response)


# --- 3. Assigned tests on the student dashboard -------------------------------------

class TestDashboard:
    def test_an_assigned_published_test_shows_before_joining(self, login, student, exam):
        publish(exam)
        html = html_of(login(student).get(reverse("student_home")))
        assert exam.title in html
        assert "Not joined" in html
        assert format_datetime(exam.closes_at) in html
        # No password: the Join link fills in the access code.
        assert reverse("student_join") + "?code=" + exam.access_code in html
        # Looking at the dashboard does not join the test.
        assert not ExamAttempt.objects.filter(student=student, exam=exam).exists()

    def test_a_test_with_a_password_does_not_give_away_the_code(self, login, student, exam):
        exam.set_password("open-sesame")
        publish(exam)
        html = html_of(login(student).get(reverse("student_home")))
        assert exam.title in html and "Not joined" in html
        assert exam.access_code not in html

    def test_unpublished_or_unassigned_tests_are_not_shown(self, login, student, other_student, exam):
        assert exam.title not in html_of(login(student).get(reverse("student_home")))
        publish(exam)
        assert exam.title not in html_of(login(other_student).get(reverse("student_home")))

    def test_the_join_link_only_fills_in_the_code(self, login, student, exam):
        publish(exam)
        client = login(student)
        html = html_of(client.get(reverse("student_join"), {"code": exam.access_code}))
        assert f'value="{exam.access_code}"' in html
        assert not ExamAttempt.objects.filter(student=student, exam=exam).exists()

    def test_what_to_do_now_shows_the_running_test(self, login, student, exam):
        publish(exam)
        start(student, exam)
        html = html_of(login(student).get(reverse("student_home")))
        assert "What to do now" in html and "Continue test" in html and "In progress" in html
        assert "ca-stats" not in html  # The row of zero statistics is gone.

    def test_nothing_to_do(self, login, student):
        html = html_of(login(student).get(reverse("student_home")))
        assert "No tests right now." in html


# --- 6. "During the test, students see" -----------------------------------------------

class TestDuringTestFeedback:
    def test_default_is_verdict_only(self, db):
        # Changed after manual testing: new tests default to "Verdict only" (see tests/test_after_ai_testing.py).
        assert Exam().during_test_feedback == Exam.DuringTestFeedback.VERDICT

    def test_full_results(self, login, student, problem, exam):
        publish(exam)
        start(student, exam)
        submission = make_submit(student, problem, exam)
        client = login(student)
        data = status_json(client, submission)
        assert data["visibility"] == "full"
        assert data["verdict"] == "WA" and len(data["results"]) == 10
        html = html_of(client.get(reverse("student_submission", args=[submission.pk])))
        assert "Wrong answer" in html and PUBLIC_RUN_OUTPUT in html

    def test_verdict_only(self, login, student, problem, exam):
        publish(exam, during_test_feedback=Exam.DuringTestFeedback.VERDICT)
        start(student, exam)
        submission = make_submit(student, problem, exam)
        client = login(student)
        data = status_json(client, submission)
        assert data["visibility"] == "verdict"
        assert data["verdict"] == "WA" and data["passed"] == 2 and data["total"] == 10
        assert data["results"] == [] and data["max_time_ms"] is None
        assert PUBLIC_RUN_OUTPUT not in str(data)
        html = html_of(client.get(reverse("student_submission", args=[submission.pk])))
        assert "Wrong answer" in html and "Passed" in html
        assert PUBLIC_RUN_OUTPUT not in html and PUBLIC_INPUT not in html
        assert "Results per test case" not in html
        test_html = html_of(client.get(reverse("student_test", args=[exam.pk])))
        assert "Tried" in test_html

    def test_only_submitted(self, login, student, problem, exam):
        publish(exam, during_test_feedback=Exam.DuringTestFeedback.SUBMITTED)
        start(student, exam)
        submission = make_submit(student, problem, exam)
        Submission.objects.filter(pk=submission.pk).update(compile_output="COMPILER_SAYS_9d8e")
        client = login(student)
        data = status_json(client, submission)
        assert data["visibility"] == "submitted"
        assert data["verdict"] == "" and data["verdict_display"] == ""
        assert data["passed"] is None and data["total"] is None and data["results"] == []
        assert data["compile_output"] == "" and data["status_display"] == "Submitted"
        assert "WA" not in str(data) and "COMPILER_SAYS" not in str(data)
        html = html_of(client.get(reverse("student_submission", args=[submission.pk])))
        assert "Submitted" in html and "releases the results" in html
        for secret in ("Wrong answer", "ca-v-wa", "Passed", PUBLIC_RUN_OUTPUT, "COMPILER_SAYS"):
            assert secret not in html, secret
        test_html = html_of(client.get(reverse("student_test", args=[exam.pk])))
        assert "Submitted" in test_html
        assert "Tried" not in test_html and "Solved" not in test_html

    @pytest.mark.parametrize("level", [Exam.DuringTestFeedback.VERDICT, Exam.DuringTestFeedback.SUBMITTED])
    def test_full_results_after_release(self, login, student, problem, exam, level):
        publish(exam, during_test_feedback=level, results_released=True)
        start(student, exam, finished=True)
        submission = make_submit(student, problem, exam)
        client = login(student)
        data = status_json(client, submission)
        assert data["visibility"] == "full" and data["verdict"] == "WA" and len(data["results"]) == 10
        html = html_of(client.get(reverse("student_submission", args=[submission.pk])))
        assert "Wrong answer" in html and PUBLIC_RUN_OUTPUT in html

    def test_released_but_still_running_stays_limited(self, login, student, problem, exam):
        publish(exam, during_test_feedback=Exam.DuringTestFeedback.SUBMITTED, results_released=True)
        start(student, exam)
        submission = make_submit(student, problem, exam)
        assert status_json(login(student), submission)["verdict"] == ""

    def test_run_results_are_not_affected(self, login, student, problem, exam):
        publish(exam, during_test_feedback=Exam.DuringTestFeedback.SUBMITTED)
        start(student, exam)
        run = make_submit(student, problem, exam, kind=Submission.Kind.RUN)
        data = status_json(login(student), run)
        assert data["visibility"] == "full" and data["verdict"] == "WA"

    def test_hidden_data_never_reaches_the_student(self, login, student, problem, exam):
        for level in Exam.DuringTestFeedback.values:
            publish(exam, during_test_feedback=level)
            ExamAttempt.objects.filter(student=student, exam=exam).delete()
            start(student, exam)
            submission = make_submit(student, problem, exam)
            client = login(student)
            for url in (reverse("student_submission_status", args=[submission.pk]),
                        reverse("student_submission", args=[submission.pk]),
                        reverse("student_test", args=[exam.pk])):
                text = html_of(client.get(url))
                assert HIDDEN_INPUT not in text and HIDDEN_OUTPUT not in text, (level, url)

    def test_teachers_always_see_everything(self, login, teacher, student, problem, exam):
        publish(exam, during_test_feedback=Exam.DuringTestFeedback.SUBMITTED)
        start(student, exam)
        submission = make_submit(student, problem, exam)
        html = html_of(login(teacher).get(reverse("teacher_submission_detail", args=[submission.pk])))
        assert "WA" in html and PUBLIC_RUN_OUTPUT in html

    def test_the_setting_is_on_the_test_form(self, login, teacher, problem):
        client = login(teacher)
        html = html_of(client.get(reverse("exam_create")))
        assert "During the test, students see" in html and 'type="radio"' in html
        response = client.post(reverse("exam_create"), exam_form_data(problem, during_test_feedback="verdict"))
        assert response.status_code == 302
        assert Exam.objects.get(title="Midterm").during_test_feedback == "verdict"

    def test_an_unknown_choice_is_refused(self, db, problem):
        form = ExamForm(exam_form_data(problem, during_test_feedback="everything"))
        assert not form.is_valid() and "during_test_feedback" in form.errors


# --- 5. 12-hour times -------------------------------------------------------------------

class TestTimeFormat:
    def test_filter_shows_twelve_hour_pakistan_time(self):
        assert ca_datetime(EVENING) == "30 Dec 2026, 11:30 PM"
        assert ca_datetime(EVENING, "seconds") == "30 Dec 2026, 11:30:00 PM"
        assert ca_datetime(EVENING, "weekday") == "Wed 30 Dec 2026, 11:30 PM"
        assert ca_time(EVENING) == "11:30 PM"

    def test_morning_noon_and_midnight(self):
        assert ca_datetime(datetime(2026, 1, 5, 3, 5, tzinfo=dt_timezone.utc)) == "5 Jan 2026, 8:05 AM"
        assert ca_time(datetime(2026, 1, 5, 7, 0, tzinfo=dt_timezone.utc)) == "12:00 PM"
        assert ca_datetime(datetime(2026, 1, 5, 19, 0, tzinfo=dt_timezone.utc)) == "6 Jan 2026, 12:00 AM"

    def test_empty_values(self):
        assert ca_datetime(None) == "" and ca_time(None) == "" and ca_datetime("") == ""

    def test_the_filter_works_in_every_template_without_load(self):
        assert Template("{{ moment|ca_datetime }}").render(Context({"moment": EVENING})) == "30 Dec 2026, 11:30 PM"

    def test_django_admin_uses_the_same_format(self):
        assert formats.date_format(to_local(EVENING), "DATETIME_FORMAT") == "30 Dec 2026, 11:30 PM"

    def test_emails_use_the_same_format(self):
        assert karachi_time(EVENING) == "Wed 30 Dec 2026, 11:30 PM"


# --- 7. On/off switches on the results page --------------------------------------------

class TestToggles:
    def settings_url(self, exam):
        return reverse("exam_results_settings", args=[exam.pk])

    def test_switch_is_shown_with_its_state(self, login, teacher, exam):
        html = html_of(login(teacher).get(reverse("exam_results", args=[exam.pk])))
        assert html.count('role="switch"') == 2
        assert 'aria-checked="false"' in html
        assert 'aria-labelledby="ca-setting-standings"' in html

    def test_switch_flips_the_setting_with_csrf(self, teacher, exam):
        client = Client(enforce_csrf_checks=True)
        client.force_login(teacher)
        client.get(reverse("exam_results", args=[exam.pk]))
        token = client.cookies["csrftoken"].value
        response = client.post(self.settings_url(exam), {"setting": "standings", "value": "on",
                                                         "csrfmiddlewaretoken": token})
        assert response.status_code == 302
        exam.refresh_from_db()
        assert exam.show_standings is True
        html = html_of(client.get(reverse("exam_results", args=[exam.pk])))
        assert 'aria-checked="true"' in html
        client.post(self.settings_url(exam), {"setting": "ai_feedback", "value": "on", "csrfmiddlewaretoken": token})
        client.post(self.settings_url(exam), {"setting": "standings", "value": "off", "csrfmiddlewaretoken": token})
        exam.refresh_from_db()
        assert exam.show_ai_feedback is True and exam.show_standings is False

    def test_without_csrf_nothing_changes(self, teacher, exam):
        client = Client(enforce_csrf_checks=True)
        client.force_login(teacher)
        response = client.post(self.settings_url(exam), {"setting": "standings", "value": "on"})
        assert response.status_code == 403
        exam.refresh_from_db()
        assert exam.show_standings is False

    def test_only_the_owner_and_admins(self, login, student, other_teacher, admin, exam):
        for user in (student, other_teacher):
            response = login(user).post(self.settings_url(exam), {"setting": "standings", "value": "on"})
            assert response.status_code == 403
            exam.refresh_from_db()
            assert exam.show_standings is False
        response = login(admin).post(self.settings_url(exam), {"setting": "standings", "value": "on"})
        assert response.status_code == 302
        exam.refresh_from_db()
        assert exam.show_standings is True

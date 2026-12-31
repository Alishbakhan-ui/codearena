"""
Admin task: the admin's tools under /manage/ (CSV import of students,
platform settings, audit log, failed and stuck submissions). No Docker, no
Celery: the judge queue, send_email_task and the worker checks are fakes.
"""
import csv
import io
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from accounts.models import User
from attempts.models import ExamAttempt
from core.audit import record
from core.models import AuditLog, PlatformSettings
from core.platform import clear_platform_settings_cache, run_rate_limits
from dashboard.student_import import CREATE, ERROR, EXISTS, check_rows
from judge.constants import Verdict
from judge.models import Submission
from judge.ratelimit import take_run_slot

BOM = chr(0xFEFF)

# --- Fixtures -----------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_judge_queue(monkeypatch):
    """Submissions are never sent to the real judging queue (every module that queues them)."""
    queued = []

    def fake(submission_id):
        queued.append(submission_id)

    for target in ("judge.services.queue_submission", "judge.rejudge.queue_submission",
                   "judge.requeue.queue_submission"):
        monkeypatch.setattr(target, fake)
    return queued


FAKE_SYSTEM = {
    "ai_provider": "anthropic", "ai_model": "some-model", "ai_enabled_env": False, "ai_key_configured": True,
    "email_host": "mailpit", "email_port": 1025, "worker": "online", "docker": "ok",
    "images": [("codearena-runner-python:latest", True)], "version": "", "commit": "",
}


@pytest.fixture(autouse=True)
def no_worker_checks(monkeypatch):
    """The pages never ping Celery, Redis or Docker."""
    status = {"worker": "online", "active": 0, "reserved": 0}
    monkeypatch.setattr("dashboard.admin_views.get_queue_status", lambda: status)
    monkeypatch.setattr("dashboard.views.get_queue_status", lambda: status)
    monkeypatch.setattr("dashboard.admin_views.get_system_status", lambda: FAKE_SYSTEM)
    monkeypatch.setattr("problems.exam_views.schedule_reminder", lambda exam, now=None: None)


@pytest.fixture(autouse=True)
def locmem_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                   "LOCATION": "codearena-test-admin"}}
    from django.core.cache import cache

    cache.clear()
    clear_platform_settings_cache()
    yield cache
    cache.clear()
    clear_platform_settings_cache()  # Never leak a settings row into other tests.


@pytest.fixture
def emails(monkeypatch):
    """Every email handed to send_email_task.delay (nothing is really sent)."""
    sent = []

    class FakeEmailTask:
        def delay(self, to_email, subject, body, email_type):
            sent.append(SimpleNamespace(to=to_email, subject=subject, body=body, type=email_type))

    monkeypatch.setattr("notifications.emails.send_email_task", FakeEmailTask())
    return sent


def set_platform(**values):
    row, _ = PlatformSettings.objects.get_or_create(pk=PlatformSettings.SINGLETON_PK)
    for name, value in values.items():
        setattr(row, name, value)
    row.save()
    clear_platform_settings_cache()
    return row


def url(name, *args):
    return reverse(name, args=args)


# --- Permissions --------------------------------------------------------------------------------

ADMIN_GET_PAGES = ["user_import", "user_import_template", "manage_settings", "manage_audit",
                   "manage_audit_csv", "manage_submissions"]
POST_ONLY = ["user_import_confirm", "manage_submissions_rejudge_all", "manage_submissions_requeue"]


@pytest.fixture
def any_submission(student, problem):
    return Submission.objects.create(user=student, problem=problem, language="python", code="print(1)",
                                     status=Submission.Status.INTERNAL_ERROR, verdict=Verdict.INTERNAL_ERROR)


class TestPermissions:
    def pages(self):
        return [url(name) for name in ADMIN_GET_PAGES] + [url("user_import_result")]

    def posts(self, submission):
        return [url(name) for name in POST_ONLY] + [url("manage_submission_rejudge", submission.pk)]

    @pytest.mark.parametrize("who", ["teacher", "student"])
    def test_others_get_403_everywhere(self, request, login, who, any_submission):
        client = login(request.getfixturevalue(who))
        for page in self.pages():
            assert client.get(page).status_code == 403, page
        for page in self.posts(any_submission) + [url("user_import"), url("manage_settings")]:
            assert client.post(page, {}).status_code == 403, page
        assert any_submission.judge_history.count() == 0  # Nothing was rejudged.
        assert not PlatformSettings.objects.exists()

    def test_anonymous_goes_to_the_admin_login(self, client):
        for page in self.pages():
            response = client.get(page)
            assert response.status_code == 302
            assert "/admin-login" in response["Location"]

    def test_admin_can_open_every_page(self, login, admin):
        client = login(admin)
        for name in ADMIN_GET_PAGES:
            assert client.get(url(name)).status_code == 200, name

    def test_get_on_post_only_actions_is_405(self, login, admin, any_submission):
        client = login(admin)
        for page in self.posts(any_submission):
            assert client.get(page).status_code == 405, page

    def test_sidebar_links(self, login, admin):
        content = login(admin).get(url("manage_home")).content.decode()
        for name in ["user_list", "user_import", "manage_settings", "manage_submissions", "manage_audit"]:
            assert f'href="{url(name)}"' in content, name


# --- 1. CSV import ------------------------------------------------------------------------------

def upload(client, text, name="students.csv", encoding="utf-8"):
    data = text if isinstance(text, bytes) else text.encode(encoding)
    return client.post(url("user_import"), {"csv_file": SimpleUploadedFile(name, data, content_type="text/csv")})


def confirm(client, **extra):
    token = client.session["admin_student_import"]["token"]
    return client.post(url("user_import_confirm"), {"token": token, **extra})


GOOD_CSV = "name,email\nAli Raza Khan,ali@example.com\nSara Ahmed,SARA@example.com\n"


class TestCheckRows:
    def test_statuses(self):
        rows = check_rows([
            (2, "Ali Khan", "ali@example.com"),
            (3, "Old Student", "student@test.local"),
            (4, "Bad", "not-an-email"),
            (5, "", "empty@example.com"),
            (6, "Ali Again", "ALI@example.com"),
        ], existing_emails=["student@test.local"])
        assert [row.status for row in rows] == [CREATE, EXISTS, ERROR, ERROR, ERROR]
        assert rows[2].reason == "Invalid email address"
        assert rows[3].reason == "Name is empty"
        assert "line 2" in rows[4].reason
        assert (rows[0].first_name, rows[0].last_name) == ("Ali", "Khan")


class TestCsvImport:
    def test_preview_saves_nothing_then_confirm_creates_students(self, login, admin, emails):
        client = login(admin)
        response = upload(client, GOOD_CSV)
        assert response.status_code == 200
        assert "Will be created" in response.content.decode()
        assert not User.objects.filter(email="ali@example.com").exists()

        response = confirm(client)
        assert response.status_code == 302
        assert response["Location"] == url("user_import_result")
        ali = User.objects.get(email="ali@example.com")
        assert ali.role == User.Role.STUDENT
        assert (ali.first_name, ali.last_name) == ("Ali", "Raza Khan")
        assert not ali.has_usable_password()  # Set from the welcome email, like admin-created accounts.
        assert User.objects.filter(email="sara@example.com", role=User.Role.STUDENT).exists()
        assert "Import finished" in client.get(url("user_import_result")).content.decode()

    def test_invitation_email_queued_per_created_student(self, login, admin, django_capture_on_commit_callbacks,
                                                         emails):
        client = login(admin)
        upload(client, GOOD_CSV)
        with django_capture_on_commit_callbacks(execute=True):
            confirm(client)
        assert sorted(email.to for email in emails) == ["ali@example.com", "sara@example.com"]
        assert {email.type for email in emails} == {"welcome"}

    def test_existing_email_skipped(self, login, admin, student, emails):
        client = login(admin)
        upload(client, "name,email\nOld Student,STUDENT@test.local\nNew One,new@example.com\n")
        confirm(client)
        assert User.objects.filter(email="student@test.local").count() == 1
        student.refresh_from_db()
        assert student.has_usable_password()  # The existing account is not touched.
        result = client.session["admin_student_import_result"]
        assert (result["created"], result["skipped"]) == (1, 1)

    def test_invalid_email_empty_name_and_duplicate_reported(self, login, admin, emails):
        client = login(admin)
        text = "name,email\nGood One,good@example.com\nBad Email,nope\n,noname@example.com\nDup,GOOD@example.com\n"
        content = upload(client, text).content.decode()
        assert "Invalid email address" in content
        assert "Name is empty" in content
        assert "Duplicate: the same email is on line 2" in content
        confirm(client)
        assert not User.objects.filter(email__in=["nope", "noname@example.com"]).exists()
        assert User.objects.filter(email="good@example.com").count() == 1
        assert client.session["admin_student_import_result"]["errors"] == 3

    def test_bom_and_header_case_and_extra_columns(self, login, admin, emails):
        client = login(admin)
        text = BOM + "Roll No,EMAIL,Name\n17,bom@example.com,Bom Student\n"
        assert "Will be created" in upload(client, text).content.decode()
        confirm(client)
        assert User.objects.filter(email="bom@example.com", first_name="Bom").exists()

    def test_more_than_500_rows_refused(self, login, admin):
        client = login(admin)
        text = "name,email\n" + "".join(f"Student {i},s{i}@example.com\n" for i in range(501))
        content = upload(client, text).content.decode()
        assert "Too many rows" in content
        assert "admin_student_import" not in client.session

    def test_more_than_1_mb_refused(self, login, admin):
        client = login(admin)
        text = "name,email\n" + "x" * (1024 * 1024)
        assert "too large" in upload(client, text).content.decode()
        assert "admin_student_import" not in client.session

    def test_a_huge_request_is_refused_before_it_is_read(self, login, admin):
        client = login(admin)
        response = upload(client, "name,email\n" + "x" * (2 * 1024 * 1024))
        assert response.status_code == 413
        assert "too large" in response.content.decode()

    def test_not_utf8_and_missing_header_refused(self, login, admin):
        client = login(admin)
        latin = upload(client, "name,email\nJos\xe9,jose@example.com\n", encoding="latin-1")
        assert "not UTF-8" in latin.content.decode()
        assert "header" in upload(client, "Ali,ali@example.com\n").content.decode()

    def test_tampered_confirm_cannot_add_rows(self, login, admin, emails):
        client = login(admin)
        upload(client, "name,email\nOnly One,one@example.com\n")
        confirm(client, email="evil@example.com", name="Evil", rows="Evil,evil@example.com",
                **{"rows[0][email]": "evil@example.com"})
        assert User.objects.filter(email="one@example.com").exists()
        assert not User.objects.filter(email="evil@example.com").exists()

    def test_wrong_token_or_second_confirm_creates_nothing(self, login, admin, emails):
        client = login(admin)
        upload(client, "name,email\nOnly One,one@example.com\n")
        response = client.post(url("user_import_confirm"), {"token": "made-up"})
        assert response.status_code == 302
        assert not User.objects.filter(email="one@example.com").exists()
        confirm(client)
        assert client.post(url("user_import_confirm"), {"token": "anything"}).status_code == 302
        assert User.objects.filter(email="one@example.com").count() == 1

    def test_audit_entry_written(self, login, admin, emails):
        client = login(admin)
        upload(client, "name,email\nA One,a@example.com\nBad,bad\n", name="class-a.csv")
        confirm(client)
        entry = AuditLog.objects.get(action=AuditLog.Action.STUDENTS_IMPORTED)
        assert entry.actor == admin
        assert entry.details["file_name"] == "class-a.csv"
        assert (entry.details["created"], entry.details["skipped"], entry.details["errors"]) == (1, 0, 1)

    def test_assign_to_a_published_test_emails_once(self, login, admin, exam, emails,
                                                    django_capture_on_commit_callbacks):
        exam.is_published = True
        exam.save(update_fields=["is_published"])
        client = login(admin)
        upload(client, "name,email\nNew Student,newbie@example.com\n")
        with django_capture_on_commit_callbacks(execute=True):
            confirm(client, exam=str(exam.pk))
        newbie = User.objects.get(email="newbie@example.com")
        assert exam.assigned_students.filter(pk=newbie.pk).exists()
        assigned = [email for email in emails if email.type == "test_assigned"]
        assert [email.to for email in assigned] == ["newbie@example.com"]

    def test_template_download(self, login, admin):
        response = login(admin).get(url("user_import_template"))
        assert response["Content-Type"].startswith("text/csv")
        assert response.content.decode().splitlines()[0] == "name,email"


# --- 2. Platform settings -----------------------------------------------------------------------

def settings_payload(**changes):
    data = {
        "enabled_languages": ["python", "c", "cpp"],
        "default_time_limit_ms": 2000, "default_memory_limit_mb": 256, "default_max_submissions": 10,
        "run_rate_limit_per_minute": 10, "run_rate_limit_per_hour": 30,
    }
    data.update(changes)
    return data


@pytest.fixture
def running_attempt(exam, student):
    exam.is_published = True
    exam.save(update_fields=["is_published"])
    now = timezone.now()
    return ExamAttempt.objects.create(
        student=student, exam=exam, started_at=now - timedelta(minutes=5),
        ends_at=now + timedelta(minutes=55), accepted_rules_at=now - timedelta(minutes=5),
    )


@pytest.mark.django_db  # run_rate_limits() and is_ai_judge_enabled() read PlatformSettings from the database.
class TestPlatformSettings:
    @pytest.mark.parametrize("kind", ["run", "submit"])
    def test_disabled_language_refused_on_run_and_submit(self, login, running_attempt, problem, kind):
        set_platform(enabled_languages=["python"])
        client = login(running_attempt.student)
        response = client.post(url("student_solve_submit", running_attempt.exam_id, problem.pk),
                               {"language": "c", "code": "int main() { return 0; }", "kind": kind})
        assert response.status_code == 409
        assert "turned off" in response.json()["error"]
        assert Submission.objects.count() == 0

    def test_enabled_language_still_accepted(self, login, running_attempt, problem, no_judge_queue):
        set_platform(enabled_languages=["python"])
        response = login(running_attempt.student).post(
            url("student_solve_submit", running_attempt.exam_id, problem.pk),
            {"language": "python", "code": "print(1)", "kind": "run"})
        assert response.status_code == 201

    def test_disabled_language_not_offered_on_the_solve_page(self, login, running_attempt, problem):
        set_platform(enabled_languages=["python", "cpp"])
        content = login(running_attempt.student).get(
            url("student_solve", running_attempt.exam_id, problem.pk)).content.decode()
        assert 'value="cpp"' in content
        assert 'value="c"' not in content

    def test_disabled_language_refused_in_try_code(self, login, teacher, problem):
        set_platform(enabled_languages=["python"])
        response = login(teacher).post(url("try_code", problem.pk),
                                       {"language": "c", "code": "int main() {}", "kind": "run"})
        assert response.status_code == 200
        assert "turned off" in response.content.decode()
        assert Submission.objects.count() == 0

    def test_disabled_language_refused_by_the_reference_check(self, problem):
        from problems.services import run_reference_check

        problem.reference_solution.language = "c"
        problem.reference_solution.save()
        set_platform(enabled_languages=["python"])
        assert "turned off" in run_reference_check(problem)

    def test_at_least_one_language_must_stay_enabled(self, login, admin):
        client = login(admin)
        response = client.post(url("manage_settings"), settings_payload(enabled_languages=[]))
        assert response.status_code == 200
        assert "Keep at least one language enabled." in response.content.decode()
        assert PlatformSettings.objects.get().enabled_languages == ["python", "c", "cpp"]

    @pytest.mark.parametrize("changes", [
        {"enabled_languages": ["python", "rust"]},
        {"run_rate_limit_per_minute": -1},
        {"default_time_limit_ms": 50},
        {"default_max_submissions": 0},
        {"run_rate_limit_per_minute": 50, "run_rate_limit_per_hour": 10},
    ])
    def test_invalid_values_refused(self, login, admin, changes):
        response = login(admin).post(url("manage_settings"), settings_payload(**changes))
        assert response.status_code == 200  # The form again, with the error.
        assert not AuditLog.objects.filter(action=AuditLog.Action.SETTINGS_CHANGED).exists()

    def test_save_writes_audit_with_old_and_new_values(self, login, admin):
        client = login(admin)
        response = client.post(url("manage_settings"), settings_payload(enabled_languages=["python", "cpp"],
                                                                         ai_judge_enabled="on"))
        assert response.status_code == 302
        row = PlatformSettings.objects.get()
        assert row.enabled_languages == ["python", "cpp"] and row.ai_judge_enabled
        entry = AuditLog.objects.get(action=AuditLog.Action.SETTINGS_CHANGED)
        assert entry.details["changes"]["enabled_languages"] == {"old": ["python", "c", "cpp"],
                                                                 "new": ["python", "cpp"]}
        assert entry.details["changes"]["ai_judge_enabled"] == {"old": False, "new": True}

    def test_defaults_prefilled_on_new_problem_and_test_forms(self, login, teacher):
        set_platform(default_time_limit_ms=3500, default_memory_limit_mb=128, default_max_submissions=4,
                     enabled_languages=["python", "cpp"])
        client = login(teacher)
        form = client.get(url("problem_create")).context["form"]
        assert form["time_limit_ms"].value() == 3500
        assert form["memory_limit_mb"].value() == 128
        exam_form = client.get(url("exam_create")).context["form"]
        assert exam_form["max_submissions_per_problem"].value() == 4
        assert exam_form["allowed_languages"].value() == ["python", "cpp"]

    def test_existing_problem_keeps_its_values(self, login, teacher, problem):
        set_platform(default_time_limit_ms=3500)
        form = login(teacher).get(url("problem_edit", problem.pk)).context["form"]
        assert form["time_limit_ms"].value() == problem.time_limit_ms

    def test_rate_limit_uses_the_settings_values(self, settings):
        settings.RUN_RATE_LIMIT_PER_MINUTE = 10
        settings.RUN_RATE_LIMIT_PER_HOUR = 30
        assert run_rate_limits() == (10, 30)  # No row yet: the .env values.
        set_platform(run_rate_limit_per_minute=2, run_rate_limit_per_hour=100)
        now = 1_000_000 * 3600 + 5  # The start of an hour, so both windows are fresh.
        assert take_run_slot(7, now=now) == 0
        assert take_run_slot(7, now=now + 1) == 0
        assert take_run_slot(7, now=now + 2) > 0

    def test_no_secret_value_on_the_settings_page(self, login, admin, settings, monkeypatch):
        settings.AI_API_KEY = "sk-test-SECRET-value-123"
        # The real system status, with Celery and Docker switched off.
        from dashboard import system_status

        monkeypatch.setattr("dashboard.admin_views.get_system_status", system_status.get_system_status)
        monkeypatch.setattr("dashboard.system_status.check_queue", lambda: "error")
        content = login(admin).get(url("manage_settings")).content.decode()
        assert "sk-test-SECRET-value-123" not in content
        assert settings.SECRET_KEY not in content
        assert "configured" in content

    def test_ai_judge_helper(self):
        from core.platform import is_ai_judge_enabled

        assert is_ai_judge_enabled() is False
        set_platform(ai_judge_enabled=True)
        assert is_ai_judge_enabled() is True


# --- 3. Audit log -------------------------------------------------------------------------------

@pytest.fixture
def audit_entries(admin, teacher, exam):
    old = record(teacher, AuditLog.Action.RESULTS_RELEASED, exam, {"emails_queued": 3})
    AuditLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
    record(admin, AuditLog.Action.REQUEUE_STUCK_ADMIN, None, {"requeued": 0, "note": '=HYPERLINK("x")'})
    return old


def csv_rows(response):
    text = response.content.decode("utf-8")
    assert text.startswith(BOM)
    return list(csv.reader(io.StringIO(text[len(BOM):])))


class TestAuditLog:
    def test_newest_first_and_filters(self, login, admin, audit_entries):
        client = login(admin)
        rows = list(client.get(url("manage_audit")).context["page"].object_list)
        assert [row.action for row in rows] == ["requeue_stuck_admin", "results_released"]

        by_action = client.get(url("manage_audit"), {"action": "results_released"}).context["page"].object_list
        assert [row.action for row in by_action] == ["results_released"]

        by_actor = client.get(url("manage_audit"), {"actor": "teacher@"}).context["page"].object_list
        assert [row.action for row in by_actor] == ["results_released"]

        today = timezone.localdate().isoformat()
        by_date = client.get(url("manage_audit"), {"date_from": today, "date_to": today}).context["page"].object_list
        assert [row.action for row in by_date] == ["requeue_stuck_admin"]

    def test_details_are_escaped(self, login, admin, exam):
        record(admin, AuditLog.Action.RESULTS_HIDDEN, exam, {"note": "<script>alert(1)</script>"})
        content = login(admin).get(url("manage_audit")).content.decode()
        assert "<script>alert(1)</script>" not in content
        assert "&lt;script&gt;" in content

    def test_csv_is_formula_safe_and_starts_with_a_bom(self, login, admin, audit_entries):
        admin.first_name = "=cmd"
        admin.save(update_fields=["first_name"])
        rows = csv_rows(login(admin).get(url("manage_audit_csv")))
        assert rows[0][0].startswith("Time")
        requeue = next(row for row in rows[1:] if row[3].startswith("Requeue"))
        assert requeue[1].startswith("'=")  # The actor name.
        for row in rows[1:]:
            for cell in row:
                assert not cell.startswith(("=", "+", "-", "@")), cell

    def test_csv_uses_the_filters(self, login, admin, audit_entries):
        rows = csv_rows(login(admin).get(url("manage_audit_csv"), {"action": "results_released"}))
        assert len(rows) == 2  # Header + one row.

    def test_read_only(self, login, admin, audit_entries):
        for name in ("manage_audit_edit", "manage_audit_delete", "audit_delete", "audit_edit", "manage_audit_entry"):
            with pytest.raises(NoReverseMatch):
                reverse(name)
        client = login(admin)
        assert client.post(url("manage_audit"), {}).status_code == 405
        assert client.post(url("manage_audit_csv"), {}).status_code == 405
        assert AuditLog.objects.count() == 2


# --- 4. Failed and stuck submissions --------------------------------------------------------------

def make_submission(user, problem, status, verdict="", kind=Submission.Kind.SUBMIT, minutes_ago=0):
    submission = Submission.objects.create(user=user, problem=problem, language="python", code="print(1)",
                                           kind=kind, status=status, verdict=verdict)
    when = timezone.now() - timedelta(minutes=minutes_ago)
    Submission.objects.filter(pk=submission.pk).update(
        created_at=when, started_at=when if status == Submission.Status.RUNNING else None
    )
    submission.refresh_from_db()
    return submission


@pytest.fixture
def board(student, problem):
    S = Submission.Status
    return SimpleNamespace(
        error=make_submission(student, problem, S.INTERNAL_ERROR, Verdict.INTERNAL_ERROR, minutes_ago=30),
        error_run=make_submission(student, problem, S.INTERNAL_ERROR, Verdict.INTERNAL_ERROR,
                                  kind=Submission.Kind.RUN, minutes_ago=20),
        accepted=make_submission(student, problem, S.FINISHED, Verdict.ACCEPTED, minutes_ago=40),
        stuck_queued=make_submission(student, problem, S.QUEUED, minutes_ago=15),
        stuck_running=make_submission(student, problem, S.RUNNING, minutes_ago=12),
        fresh_queued=make_submission(student, problem, S.QUEUED, minutes_ago=1),
    )


class TestSubmissionsAdmin:
    def test_internal_error_and_stuck_lists(self, login, admin, board):
        client = login(admin)
        errors = client.get(url("manage_submissions"), {"tab": "errors"}).context
        assert {row.pk for row in errors["rows"]} == {board.error.pk, board.error_run.pk}
        assert errors["stats"]["errors_day"] == 2
        assert errors["stats"]["stuck"] == 2
        stuck = client.get(url("manage_submissions"), {"tab": "stuck"}).context["rows"]
        assert {row.pk for row in stuck} == {board.stuck_queued.pk, board.stuck_running.pk}

    def test_rejudge_all_shown_skips_runs_and_non_errors(self, login, admin, board, no_judge_queue,
                                                         django_capture_on_commit_callbacks):
        ids = [board.error.pk, board.error_run.pk, board.fresh_queued.pk, board.accepted.pk]
        with django_capture_on_commit_callbacks(execute=True):
            login(admin).post(url("manage_submissions_rejudge_all"), {"ids": [str(i) for i in ids]})
        board.error.refresh_from_db()
        board.accepted.refresh_from_db()
        assert board.error.status == Submission.Status.QUEUED and board.error.judge_history.count() == 1
        assert board.fresh_queued.judge_history.count() == 0  # Not an Internal Error: ignored.
        assert board.accepted.verdict == Verdict.ACCEPTED
        assert no_judge_queue == [board.error.pk]
        entry = AuditLog.objects.get(action=AuditLog.Action.REJUDGE_ADMIN)
        assert (entry.details["queued"], entry.details["skipped_runs"]) == (1, 1)

    def test_rejudge_one_never_touches_a_queued_or_running_submission(self, login, admin, board):
        client = login(admin)
        for submission in (board.fresh_queued, board.stuck_running):
            client.post(url("manage_submission_rejudge", submission.pk))
            assert submission.judge_history.count() == 0
        board.stuck_running.refresh_from_db()
        assert board.stuck_running.status == Submission.Status.RUNNING
        entries = AuditLog.objects.filter(action=AuditLog.Action.REJUDGE_ADMIN)
        assert entries.count() == 2
        assert all(entry.details["skipped_in_progress"] == 1 for entry in entries)

    def test_rejudge_one_internal_error(self, login, admin, board, django_capture_on_commit_callbacks,
                                        no_judge_queue):
        with django_capture_on_commit_callbacks(execute=True):
            login(admin).post(url("manage_submission_rejudge", board.error.pk))
        board.error.refresh_from_db()
        assert board.error.status == Submission.Status.QUEUED
        assert board.error.verdict == ""
        assert no_judge_queue == [board.error.pk]
        assert AuditLog.objects.get(action=AuditLog.Action.REJUDGE_ADMIN).target_id == board.error.pk

    def test_requeue_resets_only_stuck_ones(self, login, admin, board, no_judge_queue,
                                            django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            login(admin).post(url("manage_submissions_requeue"))
        board.stuck_running.refresh_from_db()
        assert board.stuck_running.status == Submission.Status.QUEUED
        assert sorted(no_judge_queue) == sorted([board.stuck_queued.pk, board.stuck_running.pk])
        entry = AuditLog.objects.get(action=AuditLog.Action.REQUEUE_STUCK_ADMIN)
        assert entry.details["requeued"] == 2

    def test_dashboard_line_only_when_there_are_errors(self, login, admin, student, problem):
        client = login(admin)
        assert "internal error" not in client.get(url("manage_home")).content.decode()
        make_submission(student, problem, Submission.Status.INTERNAL_ERROR, Verdict.INTERNAL_ERROR)
        content = client.get(url("manage_home")).content.decode()
        assert "1 internal error in the last 24 h" in content

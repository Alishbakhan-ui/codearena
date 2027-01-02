"""
Fixes after the manual test of the AI judge:

1. "Finish test" on the problem page (student/solve.html), only while the attempt runs.
2. One live countdown on the running test page (the top bar); the header says "ends at <time>".
3. New tests default to "Verdict only" during the test; saved tests keep their value.
4. A per-user limit on "Re-run AI review" (10 a minute) and "Re-run AI for all"
   (2 per 10 minutes), and no re-run while a review is still pending.

No real AI provider is called: urllib.request.urlopen is replaced (FakeHTTP
from tests/test_ai_integration.py). The cache is a local, empty one per test.
"""
import importlib
import json
import re
from datetime import timedelta

import pytest
from django.db import migrations
from django.urls import reverse
from django.utils import timezone

from attempts.models import ExamAttempt
from core.models import AuditLog, PlatformSettings
from core.platform import clear_platform_settings_cache
from core.timefmt import format_time
from judge import ai_ratelimit, ai_review
from judge.ai_ratelimit import RERUN_ONE, RERUN_PROBLEM, take_ai_rerun_slot
from judge.ai_review import ALREADY_RUNNING
from judge.models import AIReview
from problems.models import Exam
from tests.conftest import HIDDEN_INPUT, HIDDEN_OUTPUT, PUBLIC_INPUT, PUBLIC_OUTPUT
from tests.test_ai_integration import answer, html_of, judged_submit, review
from tests.test_ai_integration import http  # noqa: F401  (a fixture)

FIXED_NOW = 1_800_000_000.0  # A window start for both limits (divisible by 600).
FINISH_CONFIRM = "Finish the test now? You cannot run or submit code afterwards."


@pytest.fixture(autouse=True)
def fresh_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                   "LOCATION": "codearena-test-after-ai"}}
    from django.core.cache import cache

    cache.clear()
    clear_platform_settings_cache()
    yield cache
    cache.clear()
    clear_platform_settings_cache()


@pytest.fixture
def fixed_clock(monkeypatch):
    """The rate limit's clock stands still (10 s into a window), so a test never crosses a window."""
    now = [FIXED_NOW + 10]
    monkeypatch.setattr(ai_ratelimit, "_now", lambda: now[0])
    return now


@pytest.fixture
def ai_on(db, settings):
    settings.AI_PROVIDER = "groq"
    settings.AI_API_KEY = "sk-test-after-ai"
    settings.AI_MODEL = "test-model"
    settings.AI_BASE_URL = ""
    settings.AI_TIMEOUT_SECONDS = 5
    settings.AI_PROMPT_VERSION = "v3"
    PlatformSettings.objects.update_or_create(pk=PlatformSettings.SINGLETON_PK, defaults={"ai_judge_enabled": True})
    clear_platform_settings_cache()
    return settings


@pytest.fixture
def run_now(monkeypatch):
    """Instead of Celery: a queued AI review runs at once (against the fake HTTP)."""
    started = []

    def fake_queue(submission_id, run_id):
        started.append(run_id)
        ai_review.run_ai_review_job(submission_id, run_id)

    monkeypatch.setattr(ai_review, "queue_ai_review", fake_queue)
    return started


@pytest.fixture
def queue_only(monkeypatch):
    """Instead of Celery: remember what would be queued, run nothing (the review stays pending)."""
    queued = []
    monkeypatch.setattr(ai_review, "queue_ai_review", lambda submission_id, run_id: queued.append(run_id))
    return queued


def make_attempt(student, exam, minutes_left=30, finished=False):
    exam.is_published = True
    exam.save(update_fields=["is_published"])
    now = timezone.now()
    return ExamAttempt.objects.create(
        student=student, exam=exam, started_at=now - timedelta(minutes=10),
        ends_at=now + timedelta(minutes=minutes_left), accepted_rules_at=now - timedelta(minutes=10),
        submitted_at=now if finished else None,
    )


def solve_url(exam, problem):
    return reverse("student_solve", args=[exam.pk, problem.pk])


# --- 1. "Finish test" on the problem page -------------------------------------------

class TestFinishOnProblemPage:
    def test_shown_while_the_attempt_runs(self, login, student, problem, exam):
        make_attempt(student, exam)
        html = html_of(login(student).get(solve_url(exam, problem)))
        assert reverse("student_test_finish", args=[exam.pk]) in html
        assert "Finish test" in html and FINISH_CONFIRM in html
        assert 'name="csrfmiddlewaretoken"' in html

    def test_not_shown_after_finishing(self, login, student, problem, exam):
        make_attempt(student, exam, finished=True)
        html = html_of(login(student).get(solve_url(exam, problem)))
        assert reverse("student_test_finish", args=[exam.pk]) not in html
        assert "Finish test" not in html

    def test_not_shown_when_time_is_up(self, login, student, problem, exam):
        make_attempt(student, exam, minutes_left=-1)
        html = html_of(login(student).get(solve_url(exam, problem)))
        assert reverse("student_test_finish", args=[exam.pk]) not in html
        assert "Time is up" in html

    def test_finishing_from_the_problem_page_works(self, login, student, problem, exam):
        attempt = make_attempt(student, exam)
        client = login(student)
        client.get(solve_url(exam, problem))
        response = client.post(reverse("student_test_finish", args=[exam.pk]), HTTP_REFERER=solve_url(exam, problem))
        # The existing finish view decides where the student lands: the test page.
        assert response.status_code == 302 and response.url == reverse("student_test", args=[exam.pk])
        attempt.refresh_from_db()
        assert attempt.submitted_at is not None
        assert "Finish test" not in html_of(client.get(solve_url(exam, problem)))


# --- 2. One live countdown on the running test page -----------------------------------

class TestOneCountdown:
    def test_running_test_page_has_one_live_countdown(self, login, student, exam):
        attempt = make_attempt(student, exam)
        html = html_of(login(student).get(reverse("student_test", args=[exam.pk])))
        assert html.count('role="timer"') == 1
        assert len(re.findall(r"data-ca-countdown\s", html)) == 1
        assert "time left" not in html
        assert f'ends at <span class="ca-num">{format_time(attempt.deadline)}</span>' in html

    def test_the_solve_page_keeps_its_top_bar_countdown(self, login, student, problem, exam):
        make_attempt(student, exam)
        html = html_of(login(student).get(solve_url(exam, problem)))
        assert html.count('role="timer"') == 1


# --- 3. "Verdict only" is the default for new tests ------------------------------------

def exam_form_data(problem, **changes):
    opens = timezone.localtime() + timedelta(days=2)
    data = {
        "title": "Midterm", "description": "",
        "opens_at": opens.strftime("%Y-%m-%dT%H:%M"),
        "closes_at": (opens + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
        "duration_minutes": "60", "allowed_languages": ["python"], "max_submissions_per_problem": "10",
        "scoring_mode": "partial", "counted_submission": "best", "wrong_attempt_penalty": "0",
        f"problem_{problem.pk}": "on", f"order_{problem.pk}": "1",
    }
    data.update(changes)
    return data


class TestFeedbackDefault:
    def test_a_new_exam_defaults_to_verdict_only(self, db, teacher):
        now = timezone.now()
        exam = Exam.objects.create(title="New", opens_at=now, closes_at=now + timedelta(hours=1), created_by=teacher)
        assert Exam.objects.get(pk=exam.pk).during_test_feedback == Exam.DuringTestFeedback.VERDICT

    def test_the_new_test_form_selects_verdict_only(self, login, teacher):
        html = html_of(login(teacher).get(reverse("exam_create")))
        checked = re.findall(r'<input[^>]*name="during_test_feedback"[^>]*>', html)
        assert [tag for tag in checked if "checked" in tag] and all(
            'value="verdict"' in tag for tag in checked if "checked" in tag
        )

    def test_a_form_post_without_the_choice_gives_verdict_only(self, login, teacher, problem):
        response = login(teacher).post(reverse("exam_create"), exam_form_data(problem))
        assert response.status_code == 302
        assert Exam.objects.get(title="Midterm").during_test_feedback == Exam.DuringTestFeedback.VERDICT

    def test_an_existing_exam_keeps_its_value(self, login, teacher, problem, exam):
        assert exam.during_test_feedback == Exam.DuringTestFeedback.FULL  # Saved before the default changed.
        response = login(teacher).post(reverse("exam_edit", args=[exam.pk]), exam_form_data(problem, title=exam.title))
        assert response.status_code == 302
        assert Exam.objects.get(pk=exam.pk).during_test_feedback == Exam.DuringTestFeedback.FULL

    def test_the_migration_only_changes_the_default(self):
        module = importlib.import_module("problems.migrations.0006_exam_during_test_feedback_default_verdict")
        operations = module.Migration.operations
        assert len(operations) == 1 and isinstance(operations[0], migrations.AlterField)
        assert operations[0].field.default == "verdict"
        assert not any(isinstance(op, (migrations.RunPython, migrations.RunSQL)) for op in operations)
        assert module.Migration.dependencies == [("problems", "0005_exam_during_test_feedback")]


# --- 4. Limits on the AI re-run buttons -------------------------------------------------

def rerun_one(client, submission, capture):
    with capture(execute=True):
        return client.post(reverse("teacher_submission_ai_rerun", args=[submission.pk]), follow=True)


def rerun_all(client, exam, problem, capture):
    with capture(execute=True):
        return client.post(reverse("exam_ai_rerun_problem", args=[exam.pk, problem.pk]), follow=True)


class TestRerunLimits:
    def test_the_helper_refuses_after_the_limit_and_does_not_count_refusals(self, fresh_cache):
        for _ in range(10):
            assert take_ai_rerun_slot(RERUN_ONE, 7, now=FIXED_NOW + 20) == 0
        assert take_ai_rerun_slot(RERUN_ONE, 7, now=FIXED_NOW + 20) == 40
        assert take_ai_rerun_slot(RERUN_ONE, 7, now=FIXED_NOW + 50) == 10
        assert fresh_cache.get(f"ai-rerun-rate:one:7:{int(FIXED_NOW // 60)}") == 10  # Refusals not counted.
        assert take_ai_rerun_slot(RERUN_ONE, 8, now=FIXED_NOW + 20) == 0  # Per user.
        assert take_ai_rerun_slot(RERUN_ONE, 7, now=FIXED_NOW + 60) == 0  # The next minute.

        assert take_ai_rerun_slot(RERUN_PROBLEM, 7, now=FIXED_NOW) == 0
        assert take_ai_rerun_slot(RERUN_PROBLEM, 7, now=FIXED_NOW + 1) == 0
        assert take_ai_rerun_slot(RERUN_PROBLEM, 7, now=FIXED_NOW + 2) == 598
        assert take_ai_rerun_slot(RERUN_PROBLEM, 7, now=FIXED_NOW + 600) == 0

    @pytest.mark.parametrize("who", ["teacher", "admin"])
    def test_rerun_one_refuses_the_11th_in_a_minute(self, who, request, ai_on, http, run_now, fixed_clock, login,  # noqa: F811
                                                    student, problem, exam, django_capture_on_commit_callbacks):
        user = request.getfixturevalue(who)
        fake = http(*[answer(score=90) for _ in range(11)])
        submission = judged_submit(student, problem, exam)
        review(submission, django_capture_on_commit_callbacks)
        client = login(user)
        for _ in range(10):
            response = rerun_one(client, submission, django_capture_on_commit_callbacks)
            assert "AI review queued" in html_of(response)
        assert len(fake.requests) == 11

        response = rerun_one(client, submission, django_capture_on_commit_callbacks)
        html = html_of(response)
        assert "Too many AI re-runs. Try again in 50 seconds." in html
        assert len(fake.requests) == 11  # Nothing queued.
        assert len(run_now) == 11
        assert AuditLog.objects.filter(action=AuditLog.Action.AI_REVIEW_RERUN_ONE).count() == 10
        assert AIReview.objects.get(submission=submission).status == AIReview.Status.DONE

    def test_rerun_all_refuses_the_third_in_ten_minutes(self, ai_on, http, run_now, fixed_clock, login, teacher,  # noqa: F811
                                                        student, problem, exam, django_capture_on_commit_callbacks):
        fake = http(answer(), answer(), answer())
        submission = judged_submit(student, problem, exam)
        review(submission, django_capture_on_commit_callbacks)
        client = login(teacher)
        for _ in range(2):
            assert "AI review queued for 1 submission" in html_of(
                rerun_all(client, exam, problem, django_capture_on_commit_callbacks))

        html = html_of(rerun_all(client, exam, problem, django_capture_on_commit_callbacks))
        assert "Too many AI re-runs. Try again in 10 minutes." in html
        assert len(fake.requests) == 3 and len(run_now) == 3  # Nothing queued.
        assert AuditLog.objects.filter(action=AuditLog.Action.AI_REVIEW_RERUN_PROBLEM).count() == 2

        # The two limits are separate: one submission can still be re-run.
        http(answer())
        assert "AI review queued" in html_of(rerun_one(client, submission, django_capture_on_commit_callbacks))

    def test_a_pending_review_cannot_be_rerun(self, ai_on, http, queue_only, fixed_clock, fresh_cache, login,  # noqa: F811
                                              teacher, student, problem, exam, django_capture_on_commit_callbacks):
        fake = http()
        submission = judged_submit(student, problem, exam)
        pending = review(submission, django_capture_on_commit_callbacks)
        assert pending.status == AIReview.Status.PENDING and len(queue_only) == 1

        html = html_of(rerun_one(login(teacher), submission, django_capture_on_commit_callbacks))
        assert "The AI review is already running for this submission." in html
        assert len(queue_only) == 1 and fake.requests == []
        assert AIReview.objects.get(submission=submission).run_id == pending.run_id
        assert not AuditLog.objects.filter(action=AuditLog.Action.AI_REVIEW_RERUN_ONE).exists()
        assert fresh_cache.get(f"ai-rerun-rate:one:{teacher.pk}:{int((FIXED_NOW + 10) // 60)}") is None  # Not counted.

    def test_rerun_all_skips_a_pending_review(self, ai_on, http, queue_only, fixed_clock, login, teacher,  # noqa: F811
                                              student, problem, exam, django_capture_on_commit_callbacks):
        submission = judged_submit(student, problem, exam)
        review(submission, django_capture_on_commit_callbacks)
        html = html_of(rerun_all(login(teacher), exam, problem, django_capture_on_commit_callbacks))
        assert "AI review queued for 0 submissions" in html and "1 skipped" in html
        assert len(queue_only) == 1


# --- 5. A stuck "pending" review (its worker died) can be re-run --------------------------

def queued_minutes_ago(item, minutes):
    """Move queued_at back in time (instead of waiting): None = a row from before queued_at existed."""
    when = None if minutes is None else timezone.now() - timedelta(minutes=minutes)
    AIReview.objects.filter(pk=item.pk).update(queued_at=when)


class TestStuckPendingReview:
    def test_queued_at_is_set_on_every_queue(self, ai_on, queue_only, fixed_clock, login, teacher, student,
                                             problem, exam, django_capture_on_commit_callbacks):
        submission = judged_submit(student, problem, exam)
        before = timezone.now()
        first = review(submission, django_capture_on_commit_callbacks)
        assert first.status == AIReview.Status.PENDING and first.queued_at >= before

        queued_minutes_ago(first, 11)
        rerun_one(login(teacher), submission, django_capture_on_commit_callbacks)
        again = AIReview.objects.get(submission=submission)
        assert again.queued_at >= before and again.run_id != first.run_id

        queued_minutes_ago(again, 11)
        rerun_all(login(teacher), exam, problem, django_capture_on_commit_callbacks)
        last = AIReview.objects.get(submission=submission)
        assert last.queued_at >= before and last.run_id != again.run_id
        assert len(queue_only) == 3

    @pytest.mark.parametrize("minutes", [0, 9])
    def test_a_fresh_pending_review_is_refused(self, minutes, ai_on, queue_only, fixed_clock, login, teacher, student,
                                               problem, exam, django_capture_on_commit_callbacks):
        submission = judged_submit(student, problem, exam)
        pending = review(submission, django_capture_on_commit_callbacks)
        queued_minutes_ago(pending, minutes)
        html = html_of(rerun_one(login(teacher), submission, django_capture_on_commit_callbacks))
        assert ALREADY_RUNNING in html
        assert len(queue_only) == 1
        assert AIReview.objects.get(submission=submission).run_id == pending.run_id

    @pytest.mark.parametrize("minutes", [11, None], ids=["queued-11-minutes-ago", "no-queued-at"])
    def test_a_stuck_pending_review_can_be_rerun(self, minutes, ai_on, queue_only, fixed_clock, login, teacher,
                                                 student, problem, exam, django_capture_on_commit_callbacks):
        submission = judged_submit(student, problem, exam)
        stuck = review(submission, django_capture_on_commit_callbacks)
        queued_minutes_ago(stuck, minutes)
        before = timezone.now()
        html = html_of(rerun_one(login(teacher), submission, django_capture_on_commit_callbacks))
        assert "AI review queued" in html and ALREADY_RUNNING not in html
        item = AIReview.objects.get(submission=submission)
        assert item.status == AIReview.Status.PENDING
        assert item.run_id != stuck.run_id and item.run_id == queue_only[-1]
        assert item.queued_at >= before
        assert len(queue_only) == 2
        assert AuditLog.objects.filter(action=AuditLog.Action.AI_REVIEW_RERUN_ONE).count() == 1

    def test_the_late_result_of_the_stuck_run_is_dropped(self, ai_on, queue_only, fixed_clock, login, teacher,
                                                         student, problem, exam, django_capture_on_commit_callbacks):
        submission = judged_submit(student, problem, exam)
        stuck = review(submission, django_capture_on_commit_callbacks)
        queued_minutes_ago(stuck, 11)
        rerun_one(login(teacher), submission, django_capture_on_commit_callbacks)
        assert not ai_review.finish_review(submission.pk, stuck.run_id, AIReview.Status.FAILED, error_message="late")
        assert AIReview.objects.get(submission=submission).status == AIReview.Status.PENDING

    def test_rerun_all_requeues_stuck_reviews_and_skips_fresh_ones(self, ai_on, queue_only, fixed_clock, login,
                                                                   teacher, student, other_student, problem, exam,
                                                                   django_capture_on_commit_callbacks):
        exam.assigned_students.add(other_student)
        fresh = judged_submit(student, problem, exam)
        old = judged_submit(other_student, problem, exam)
        legacy = judged_submit(other_student, problem, exam)
        fresh_review = review(fresh, django_capture_on_commit_callbacks)
        old_review = review(old, django_capture_on_commit_callbacks)
        legacy_review = review(legacy, django_capture_on_commit_callbacks)
        queued_minutes_ago(old_review, 11)
        queued_minutes_ago(legacy_review, None)
        assert len(queue_only) == 3

        html = html_of(rerun_all(login(teacher), exam, problem, django_capture_on_commit_callbacks))
        assert "AI review queued for 2 submissions" in html and "1 skipped" in html
        assert len(queue_only) == 5
        assert AIReview.objects.get(submission=fresh).run_id == fresh_review.run_id  # Left alone.
        for submission, before in ((old, old_review), (legacy, legacy_review)):
            item = AIReview.objects.get(submission=submission)
            assert item.run_id != before.run_id and item.queued_at is not None
        entry = AuditLog.objects.get(action=AuditLog.Action.AI_REVIEW_RERUN_PROBLEM)
        assert entry.details["queued"] == 2 and entry.details["skipped"] == 1


# --- 6. The problem page reloads by script, not <meta refresh> ----------------------------

AUTO_RELOAD = "data-ca-auto-reload"


def problem_page(client, problem):
    return html_of(client.get(reverse("problem_detail", args=[problem.pk])))


class TestProblemPageAutoReload:
    def test_no_meta_refresh_and_no_reload_when_nothing_runs(self, login, teacher, problem):
        html = problem_page(login(teacher), problem)
        assert "http-equiv" not in html
        assert AUTO_RELOAD not in html

    def test_reload_while_the_reference_check_runs(self, login, teacher, problem):
        problem.reference_check_report = {"run_id": "abc123", "message": "The reference check is running..."}
        problem.save(update_fields=["reference_check_report"])
        client = login(teacher)
        html = problem_page(client, problem)
        assert AUTO_RELOAD in html and "http-equiv" not in html

        problem.reference_check_report = {"message": "All tests passed."}  # Finished: no run_id.
        problem.save(update_fields=["reference_check_report"])
        assert AUTO_RELOAD not in problem_page(client, problem)

    def test_reload_while_the_ai_helper_runs(self, ai_on, login, teacher, problem):
        from judge.models import AITestCaseRequest

        item = AITestCaseRequest.objects.create(problem=problem, requested_by=teacher,
                                                status=AITestCaseRequest.Status.PENDING)
        client = login(teacher)
        html = problem_page(client, problem)
        assert AUTO_RELOAD in html and "http-equiv" not in html

        item.status = AITestCaseRequest.Status.DONE
        item.save(update_fields=["status"])
        assert AUTO_RELOAD not in problem_page(client, problem)

    def test_the_script_reloads_and_keeps_the_hash(self):
        from django.conf import settings as django_settings

        script = (django_settings.BASE_DIR / "static" / "js" / "codearena.js").read_text(encoding="utf-8")
        assert "[data-ca-auto-reload]" in script and "window.location.reload()" in script

    def test_tab_panels_draw_no_focus_ring(self):
        from django.conf import settings as django_settings

        css = (django_settings.BASE_DIR / "static" / "css" / "codearena.css").read_text(encoding="utf-8")
        assert ".tab-pane:focus-visible { outline: none; }" in css.replace(".tab-pane:focus,\n", "")
        assert ":focus-visible {\n  outline: 2px solid var(--ca-focus);" in css  # The global ring stays.


# --- 7. The problem page polls a small JSON status instead of reloading ------------------

def status_of(client, problem):
    return client.get(reverse("problem_status", args=[problem.pk]))


def start_reference_check(problem):
    problem.reference_check_report = {"run_id": "abc123", "message": "The reference check is running..."}
    problem.save(update_fields=["reference_check_report"])


class TestProblemStatusEndpoint:
    def test_nothing_running(self, login, teacher, problem):
        response = status_of(login(teacher), problem)
        assert response.status_code == 200 and response["Content-Type"] == "application/json"
        assert response.json() == {"reference_check_running": False, "ai_test_cases_running": False, "running": False}
        assert "no-cache" in response["Cache-Control"] or "max-age=0" in response["Cache-Control"]

    def test_reference_check_running(self, login, teacher, problem):
        start_reference_check(problem)
        data = status_of(login(teacher), problem).json()
        assert data == {"reference_check_running": True, "ai_test_cases_running": False, "running": True}

    def test_ai_helper_running_then_done(self, ai_on, login, teacher, problem):
        from judge.models import AITestCaseRequest

        item = AITestCaseRequest.objects.create(problem=problem, requested_by=teacher,
                                                status=AITestCaseRequest.Status.PENDING,
                                                suggestions=[{"input": "SECRET_SUGGESTED_INPUT", "reason": "r"}])
        client = login(teacher)
        assert status_of(client, problem).json() == {
            "reference_check_running": False, "ai_test_cases_running": True, "running": True,
        }
        item.status = AITestCaseRequest.Status.DONE
        item.save(update_fields=["status"])
        assert status_of(client, problem).json()["ai_test_cases_running"] is False

    def test_an_admin_may_read_it(self, login, admin, problem):
        start_reference_check(problem)
        assert status_of(login(admin), problem).json()["reference_check_running"] is True

    def test_student_and_other_teacher_are_refused(self, login, student, other_teacher, problem):
        assert status_of(login(student), problem).status_code in (403, 404)
        assert status_of(login(other_teacher), problem).status_code in (403, 404)
        assert login(other_teacher).get(reverse("problem_status", args=[problem.pk + 999])).status_code == 404

    def test_post_is_not_allowed(self, login, teacher, problem):
        assert login(teacher).post(reverse("problem_status", args=[problem.pk])).status_code == 405

    def test_no_test_case_data_in_the_response(self, ai_on, login, teacher, problem):
        from judge.models import AITestCaseRequest

        start_reference_check(problem)
        AITestCaseRequest.objects.create(problem=problem, requested_by=teacher, status=AITestCaseRequest.Status.PENDING,
                                         suggestions=[{"input": "SECRET_SUGGESTED_INPUT", "reason": "r"}])
        text = status_of(login(teacher), problem).content.decode("utf-8")
        assert set(json.loads(text)) == {"reference_check_running", "ai_test_cases_running", "running"}
        for case in problem.test_cases.all():
            for value in (case.input_data.strip(), case.expected_output.strip()):
                assert not value or value not in text
        for secret in (HIDDEN_INPUT, HIDDEN_OUTPUT, PUBLIC_INPUT, PUBLIC_OUTPUT, "SECRET_SUGGESTED_INPUT", "abc123"):
            assert secret not in text


class TestProblemPageMarker:
    def test_marker_while_running_points_at_the_status(self, login, teacher, problem):
        start_reference_check(problem)
        html = problem_page(login(teacher), problem)
        assert AUTO_RELOAD in html
        assert f'data-status-url="{reverse("problem_status", args=[problem.pk])}"' in html
        assert "reference_check_running" in html and "Still working?" in html
        assert "http-equiv" not in html

    def test_no_marker_when_nothing_runs(self, login, teacher, problem):
        assert AUTO_RELOAD not in problem_page(login(teacher), problem)

    def test_no_marker_for_a_teacher_who_cannot_read_the_status(self, login, other_teacher, problem):
        start_reference_check(problem)
        assert AUTO_RELOAD not in problem_page(login(other_teacher), problem)

    def test_the_script_polls_and_does_not_loop(self):
        from django.conf import settings as django_settings

        script = (django_settings.BASE_DIR / "static" / "js" / "codearena.js").read_text(encoding="utf-8")
        assert "setInterval(function () { window.location.reload" not in script  # The old 3 s loop is gone.
        assert "data-status-url" in script and "10 * 60 * 1000" in script and "2000" in script

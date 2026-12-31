"""
Task 5C-2: auto-submit when the time runs out, the browser's final submit,
exam integrity events, accepting the rules before starting, and the exam
emails. No Docker: the judge queue and send_email_task are replaced by fakes.
"""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.urls import reverse
from django.utils import timezone

from attempts.autosubmit import AUTOSUBMIT_DELAY, run_autosubmit, select_drafts_to_submit
from attempts.models import CodeDraft, ExamAttempt, ExamNotice, TabSwitchEvent
from judge.models import Submission

# --- Fixtures -----------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_judge_queue(monkeypatch):
    """Submissions are never sent to the real judging queue."""
    queued = []
    monkeypatch.setattr("judge.services.queue_submission", lambda submission_id: queued.append(submission_id))
    return queued


@pytest.fixture(autouse=True)
def no_scheduling(monkeypatch):
    """Celery tasks are never sent to the broker (auto-submit and reminder scheduling are recorded instead)."""
    scheduled = []
    monkeypatch.setattr("attempts.autosubmit.schedule_autosubmit",
                        lambda attempt_id, ends_at: scheduled.append((attempt_id, ends_at)))
    monkeypatch.setattr("problems.exam_views.schedule_reminder", lambda exam, now=None: scheduled.append(exam.pk))
    return scheduled


@pytest.fixture(autouse=True)
def locmem_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                   "LOCATION": "codearena-test-5c2"}}
    from django.core.cache import cache

    cache.clear()
    yield cache
    cache.clear()


@pytest.fixture
def emails(monkeypatch):
    """Every email handed to send_email_task.delay (nothing is really sent)."""
    sent = []

    class FakeEmailTask:
        def delay(self, to_email, subject, body, email_type):
            sent.append(SimpleNamespace(to=to_email, subject=subject, body=body, type=email_type))

    monkeypatch.setattr("notifications.emails.send_email_task", FakeEmailTask())
    return sent


@pytest.fixture
def published_exam(exam):
    exam.is_published = True
    exam.save(update_fields=["is_published"])
    return exam


@pytest.fixture
def running_attempt(published_exam, student):
    now = timezone.now()
    return ExamAttempt.objects.create(
        student=student, exam=published_exam, started_at=now - timedelta(minutes=5),
        ends_at=now + timedelta(minutes=55), accepted_rules_at=now - timedelta(minutes=5),
    )


def ended_attempt(exam, student, seconds_ago=60):
    """An attempt whose time ran out seconds_ago seconds ago."""
    now = timezone.now()
    return ExamAttempt.objects.create(
        student=student, exam=exam, started_at=now - timedelta(minutes=60),
        ends_at=now - timedelta(seconds=seconds_ago), accepted_rules_at=now - timedelta(minutes=60),
    )


def make_draft(attempt, problem, code, saved_at, language="python"):
    draft = CodeDraft.objects.create(student=attempt.student, problem=problem, attempt=attempt,
                                     language=language, code=code)
    CodeDraft.objects.filter(pk=draft.pk).update(updated_at=saved_at)  # auto_now: set the time afterwards.
    draft.refresh_from_db()
    return draft


def make_submission(attempt, problem, code, created_at=None, kind=Submission.Kind.SUBMIT,
                    status=Submission.Status.FINISHED, **extra):
    submission = Submission.objects.create(user=attempt.student, problem=problem, exam=attempt.exam,
                                           language="python", code=code, kind=kind, status=status, **extra)
    if created_at is not None:
        Submission.objects.filter(pk=submission.pk).update(created_at=created_at)
        submission.refresh_from_db()
    return submission


def auto_submits(attempt, problem=None):
    query = Submission.objects.filter(user=attempt.student, exam=attempt.exam, auto_submitted=True)
    return query.filter(problem=problem) if problem is not None else query


# --- 1. Which drafts to submit (pure function) -------------------------------------------------

END = timezone.now()


def draft(problem_id, minutes_before_end, code="print(1)", language="python"):
    return SimpleNamespace(problem_id=problem_id, language=language, code=code,
                           updated_at=END - timedelta(minutes=minutes_before_end))


def submit(minutes_before_end, code="print(0)", language="python"):
    return SimpleNamespace(created_at=END - timedelta(minutes=minutes_before_end), language=language, code=code)


class TestSelectDrafts:
    def test_draft_newer_than_last_submit_is_submitted(self):
        chosen = select_drafts_to_submit([draft(1, 2)], {1: submit(10)}, END)
        assert set(chosen) == {1}

    def test_draft_older_than_last_submit_is_skipped(self):
        assert select_drafts_to_submit([draft(1, 10)], {1: submit(2)}, END) == {}

    def test_draft_without_any_submit_is_submitted(self):
        assert set(select_drafts_to_submit([draft(1, 5)], {}, END)) == {1}

    def test_drafts_saved_after_the_end_are_ignored(self):
        late = SimpleNamespace(problem_id=1, language="python", code="late", updated_at=END + timedelta(seconds=5))
        exactly = SimpleNamespace(problem_id=2, language="python", code="end", updated_at=END)
        assert select_drafts_to_submit([late, exactly], {}, END) == {}
        # An earlier draft of the same problem is still used.
        earlier = draft(1, 3, code="earlier")
        assert select_drafts_to_submit([late, earlier], {}, END)[1].code == "earlier"

    def test_no_draft_means_nothing(self):
        assert select_drafts_to_submit([], {1: submit(5)}, END) == {}
        assert select_drafts_to_submit([], {}, END) == {}

    def test_the_latest_draft_per_problem_wins(self):
        chosen = select_drafts_to_submit([draft(1, 9, "old", "c"), draft(1, 1, "new", "python")], {}, END)
        assert chosen[1].code == "new"

    def test_same_code_as_last_submit_is_skipped(self):
        assert select_drafts_to_submit([draft(1, 1, "print(0)  \n")], {1: submit(5, "print(0)")}, END) == {}

    def test_empty_draft_is_skipped(self):
        assert select_drafts_to_submit([draft(1, 1, "   \n")], {}, END) == {}


# --- 2. The server auto-submit ----------------------------------------------------------------

@pytest.mark.django_db
class TestServerAutoSubmit:
    def test_submits_the_last_saved_draft(self, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student)
        make_submission(attempt, problem, "print(0)", created_at=attempt.ends_at - timedelta(minutes=10))
        make_draft(attempt, problem, "print(input())", attempt.ends_at - timedelta(minutes=2))
        result = run_autosubmit(attempt.pk)
        assert result.status == "done"
        created = auto_submits(attempt, problem).get()
        assert created.code == "print(input())"
        assert created.kind == Submission.Kind.SUBMIT
        attempt.refresh_from_db()
        assert attempt.auto_submitted_at is not None

    def test_running_twice_still_one_auto_submit_per_problem(self, published_exam, student, problem, emails,
                                                             django_capture_on_commit_callbacks):
        attempt = ended_attempt(published_exam, student)
        make_draft(attempt, problem, "print(input())", attempt.ends_at - timedelta(minutes=2))
        with django_capture_on_commit_callbacks(execute=True):
            assert run_autosubmit(attempt.pk).status == "done"
        with django_capture_on_commit_callbacks(execute=True):
            assert run_autosubmit(attempt.pk).status == "already_done"  # The task delivered a second time.
        assert auto_submits(attempt, problem).count() == 1
        # ONE combined email for the attempt.
        assert [email.type for email in emails] == ["submission_received"]
        # Even without the "done" marker, a problem never gets a second auto-submit.
        ExamAttempt.objects.filter(pk=attempt.pk).update(auto_submitted_at=None)
        run_autosubmit(attempt.pk)
        assert auto_submits(attempt, problem).count() == 1

    def test_respects_the_submission_limit(self, published_exam, student, problem):
        published_exam.max_submissions_per_problem = 1
        published_exam.save(update_fields=["max_submissions_per_problem"])
        attempt = ended_attempt(published_exam, student)
        make_submission(attempt, problem, "print(0)", created_at=attempt.ends_at - timedelta(minutes=10))
        make_draft(attempt, problem, "print(input())", attempt.ends_at - timedelta(minutes=2))
        result = run_autosubmit(attempt.pk)
        assert auto_submits(attempt).count() == 0
        assert result.skipped == {problem.pk: "submission limit reached"}

    def test_skips_a_problem_with_a_submission_in_progress(self, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student)
        make_submission(attempt, problem, "print(0)", kind=Submission.Kind.RUN, status=Submission.Status.QUEUED,
                        created_at=attempt.ends_at - timedelta(minutes=10))
        make_draft(attempt, problem, "print(input())", attempt.ends_at - timedelta(minutes=2))
        result = run_autosubmit(attempt.pk)
        assert auto_submits(attempt).count() == 0
        assert problem.pk in result.skipped

    def test_not_before_the_end(self, running_attempt, problem):
        make_draft(running_attempt, problem, "print(1)", timezone.now() - timedelta(minutes=1))
        result = run_autosubmit(running_attempt.pk)
        assert result.status == "not_ended"
        assert auto_submits(running_attempt).count() == 0
        running_attempt.refresh_from_db()
        assert running_attempt.auto_submitted_at is None

    def test_finished_early_submits_nothing(self, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student)
        ExamAttempt.objects.filter(pk=attempt.pk).update(submitted_at=attempt.ends_at - timedelta(minutes=5))
        make_draft(attempt, problem, "print(1)", attempt.ends_at - timedelta(minutes=10))
        assert run_autosubmit(attempt.pk).status == "finished_early"
        assert auto_submits(attempt).count() == 0

    def test_autosubmit_expired_command(self, published_exam, student, problem):
        from django.core.management import call_command

        attempt = ended_attempt(published_exam, student, seconds_ago=int(AUTOSUBMIT_DELAY.total_seconds()) + 30)
        make_draft(attempt, problem, "print(input())", attempt.ends_at - timedelta(minutes=2))
        call_command("autosubmit_expired")
        call_command("autosubmit_expired")
        assert auto_submits(attempt, problem).count() == 1


# --- 3. The browser's final submit -------------------------------------------------------------

@pytest.mark.django_db
class TestFinalSubmit:
    def url(self, exam, problem):
        return reverse("student_solve_final_submit", args=[exam.pk, problem.pk])

    def test_submits_the_pre_end_draft_and_only_once(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=5)
        make_draft(attempt, problem, "print(1)\n", attempt.ends_at - timedelta(minutes=1))
        client = login(student)
        response = client.post(self.url(published_exam, problem))
        assert response.status_code == 201
        assert response.json()["message"] == "Time is up. Your last saved code was submitted."
        assert auto_submits(attempt, problem).get().code == "print(1)\n"
        again = client.post(self.url(published_exam, problem))
        assert again.status_code == 200
        assert again.json()["submitted"] is False
        assert auto_submits(attempt).count() == 1

    def test_code_sent_after_the_end_is_ignored(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=5)
        make_draft(attempt, problem, "print(1)\n", attempt.ends_at - timedelta(minutes=1))
        response = login(student).post(self.url(published_exam, problem), {
            "language": "cpp", "code": "print(1)\nwritten_after_the_end()\n",
        })
        assert response.status_code == 201
        created = auto_submits(attempt, problem).get()
        assert created.code == "print(1)\n"
        assert created.language == "python"

    def test_a_draft_saved_after_the_end_is_ignored(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=5)
        make_draft(attempt, problem, "print('before')\n", attempt.ends_at - timedelta(minutes=1))
        make_draft(attempt, problem, "int main() {}\n", attempt.ends_at + timedelta(seconds=2), language="c")
        assert login(student).post(self.url(published_exam, problem)).status_code == 201
        assert auto_submits(attempt, problem).get().code == "print('before')\n"

    def test_no_saved_draft_submits_nothing(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=5)
        response = login(student).post(self.url(published_exam, problem), {"language": "python", "code": "x = 1\n"})
        assert response.status_code == 200
        assert response.json()["submitted"] is False
        assert auto_submits(attempt).count() == 0

    def test_never_two_auto_submits_with_the_server_auto_submit(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=5)
        make_draft(attempt, problem, "print(1)\n", attempt.ends_at - timedelta(minutes=1))
        assert login(student).post(self.url(published_exam, problem)).status_code == 201
        assert run_autosubmit(attempt.pk).status == "done"
        assert auto_submits(attempt, problem).count() == 1
        # And the other way round: after the server auto-submit, the browser's request adds nothing.
        assert login(student).post(self.url(published_exam, problem)).json()["submitted"] is False
        assert auto_submits(attempt, problem).count() == 1

    def test_refused_after_30_seconds(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=40)
        make_draft(attempt, problem, "print(1)\n", attempt.ends_at - timedelta(minutes=1))
        response = login(student).post(self.url(published_exam, problem), {"language": "python", "code": "print(1)\n"})
        assert response.status_code == 409
        assert auto_submits(attempt).count() == 0

    def test_refused_for_another_students_attempt(self, login, published_exam, student, other_student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=5)
        make_draft(attempt, problem, "print(1)\n", attempt.ends_at - timedelta(minutes=1))
        response = login(other_student).post(self.url(published_exam, problem),
                                             {"language": "python", "code": "print(1)\n"})
        assert response.status_code == 404
        assert Submission.objects.count() == 0

    def test_a_save_after_the_end_is_refused(self, login, published_exam, student, problem):
        attempt = ended_attempt(published_exam, student, seconds_ago=1)
        make_draft(attempt, problem, "print(1)\n", attempt.ends_at - timedelta(minutes=1))
        client = login(student)
        response = client.post(reverse("student_solve_draft", args=[published_exam.pk, problem.pk]),
                               {"language": "python", "code": "print(1)\nlate()\n"})
        assert response.status_code == 403
        assert response.json()["time_up"] is True
        assert client.post(self.url(published_exam, problem)).status_code == 201
        assert auto_submits(attempt, problem).get().code == "print(1)\n"

    def test_refused_before_the_end(self, login, running_attempt, problem):
        make_draft(running_attempt, problem, "print(1)\n", timezone.now() - timedelta(minutes=1))
        response = login(running_attempt.student).post(self.url(running_attempt.exam, problem),
                                                       {"language": "python", "code": "print(1)\n"})
        assert response.status_code == 409


# --- 4. Integrity events --------------------------------------------------------------------------

@pytest.mark.django_db
class TestIntegrityEvents:
    def post(self, client, attempt, kind):
        response = client.post(reverse("student_test_tab_switch", args=[attempt.exam_id]), {"kind": kind})
        # Each test event is a new one, not a repeat of the last (the server drops repeats within 1-2 s).
        TabSwitchEvent.objects.update(created_at=timezone.now() - timedelta(seconds=10))
        return response

    def test_each_kind_is_recorded(self, login, running_attempt):
        client = login(running_attempt.student)
        for kind in ("hidden", "paste_attempt", "fullscreen_exit", "blur", "tab_switch"):
            assert self.post(client, running_attempt, kind).status_code == 200
        types = list(running_attempt.tab_switches.order_by("id").values_list("event_type", flat=True))
        assert types == ["tab_switch", "paste_attempt", "fullscreen_exit", "tab_switch", "tab_switch"]
        kinds = list(running_attempt.tab_switches.order_by("id").values_list("kind", flat=True))
        assert kinds == ["hidden", "", "", "blur", "hidden"]

    def test_an_invalid_kind_is_refused(self, login, running_attempt):
        client = login(running_attempt.student)
        for kind in ("screenshot", "", "TAB_SWITCH"):
            assert self.post(client, running_attempt, kind).status_code == 400
        assert running_attempt.tab_switches.count() == 0

    def test_tab_switch_count_counts_tab_switches_only(self, login, running_attempt):
        client = login(running_attempt.student)
        for _ in range(4):
            self.post(client, running_attempt, "paste_attempt")
            self.post(client, running_attempt, "fullscreen_exit")
        response = self.post(client, running_attempt, "hidden")
        assert response.json() == {"count": 1, "flagged": False}
        running_attempt.refresh_from_db()
        assert running_attempt.tab_switch_count == 1
        assert not running_attempt.flagged_for_review
        assert running_attempt.tab_switches.count() == 9

    def test_flag_after_3_tab_switches(self, login, running_attempt):
        client = login(running_attempt.student)
        for expected in (1, 2):
            assert self.post(client, running_attempt, "hidden").json() == {"count": expected, "flagged": False}
        assert self.post(client, running_attempt, "blur").json() == {"count": 3, "flagged": True}

    def test_paste_attempts_at_most_one_per_2_seconds(self, login, running_attempt):
        client = login(running_attempt.student)
        url = reverse("student_test_tab_switch", args=[running_attempt.exam_id])
        for _ in range(3):
            client.post(url, {"kind": "paste_attempt"})
        assert running_attempt.tab_switches.filter(event_type="paste_attempt").count() == 1

    def test_teacher_sees_counts_per_kind(self, login, teacher, running_attempt):
        client = login(running_attempt.student)
        self.post(client, running_attempt, "hidden")
        self.post(client, running_attempt, "paste_attempt")
        self.post(client, running_attempt, "paste_attempt")
        teacher_client = login(teacher)
        csv_text = teacher_client.get(reverse("exam_results_csv", args=[running_attempt.exam_id])).content.decode()
        header, row = csv_text.splitlines()[:2]
        assert header.endswith("Total,Tab switches,Paste attempts,Fullscreen exits,Flagged")
        assert row.endswith(",1,2,0,no")
        page = teacher_client.get(reverse("exam_attempt_detail", args=[running_attempt.exam_id, running_attempt.pk]))
        assert page.status_code == 200
        assert "Paste attempt" in page.content.decode()
        assert teacher_client.get(reverse("exam_results", args=[running_attempt.exam_id])).status_code == 200


# --- 5. Accepting the rules before starting ----------------------------------------------------------

@pytest.mark.django_db
class TestAcceptRules:
    def test_start_without_accepting_is_refused(self, login, published_exam, student):
        attempt = ExamAttempt.objects.create(student=student, exam=published_exam)
        client = login(student)
        client.post(reverse("student_test_start", args=[published_exam.pk]))
        attempt.refresh_from_db()
        assert attempt.started_at is None
        assert attempt.accepted_rules_at is None

    def test_service_refuses_without_accepting(self, published_exam, student):
        from attempts.services import JoinRefused, start_attempt

        attempt = ExamAttempt.objects.create(student=student, exam=published_exam)
        with pytest.raises(JoinRefused):
            start_attempt(attempt)
        attempt.refresh_from_db()
        assert attempt.started_at is None

    def test_start_with_accepting_schedules_the_auto_submit(self, login, published_exam, student, no_scheduling,
                                                             django_capture_on_commit_callbacks):
        attempt = ExamAttempt.objects.create(student=student, exam=published_exam)
        with django_capture_on_commit_callbacks(execute=True):
            login(student).post(reverse("student_test_start", args=[published_exam.pk]), {"accept_rules": "1"})
        attempt.refresh_from_db()
        assert attempt.started_at is not None
        assert attempt.accepted_rules_at is not None
        assert no_scheduling == [(attempt.pk, attempt.ends_at)]


# --- 6. Emails --------------------------------------------------------------------------------------

@pytest.mark.django_db
class TestEmails:
    def test_assigned_sent_once_per_student(self, login, teacher, exam, student, other_student, emails,
                                            django_capture_on_commit_callbacks):
        exam.assigned_students.add(other_student)
        url = reverse("exam_publish", args=[exam.pk])
        client = login(teacher)
        with django_capture_on_commit_callbacks(execute=True):
            client.post(url, {"action": "publish"})
            client.post(url, {"action": "unpublish"})
            client.post(url, {"action": "publish"})
        assigned = [email for email in emails if email.type == "test_assigned"]
        assert sorted(email.to for email in assigned) == sorted([student.email, other_student.email])
        assert ExamNotice.objects.filter(exam=exam, kind=ExamNotice.Kind.ASSIGNED).count() == 2
        # No password: the access code is in the email.
        assert exam.access_code in assigned[0].body

    def test_assigned_has_no_access_code_with_a_password(self, exam, student, emails,
                                                         django_capture_on_commit_callbacks):
        from attempts.notices import notify_assigned

        exam.set_password("secret-pass")
        exam.is_published = True
        exam.save()
        with django_capture_on_commit_callbacks(execute=True):
            assert notify_assigned(exam) == 1
        assert exam.access_code not in emails[0].body

    def test_students_added_later_get_it_once(self, exam, student, other_student, emails,
                                              django_capture_on_commit_callbacks):
        from attempts.notices import notify_assigned

        exam.is_published = True
        exam.save(update_fields=["is_published"])
        with django_capture_on_commit_callbacks(execute=True):
            notify_assigned(exam)
            exam.assigned_students.add(other_student)
            notify_assigned(exam)
            notify_assigned(exam)
        assert [email.to for email in emails] == [student.email, other_student.email]

    def reminder_exam(self, exam):
        now = timezone.now()
        exam.opens_at = now + timedelta(minutes=61)
        exam.closes_at = now + timedelta(hours=5)
        exam.is_published = True
        exam.save()
        return exam

    def test_reminder_sent_once(self, exam, student, emails, django_capture_on_commit_callbacks):
        from attempts.notices import send_reminders

        exam = self.reminder_exam(exam)
        with django_capture_on_commit_callbacks(execute=True):
            assert send_reminders(exam.pk, exam.opens_at.timestamp()) == 1
            assert send_reminders(exam.pk, exam.opens_at.timestamp()) == 0  # Delivered twice.
        assert [email.type for email in emails] == ["test_reminder"]

    def test_reminder_skipped_if_unpublished(self, exam, student, emails, django_capture_on_commit_callbacks):
        from attempts.notices import send_reminders

        exam = self.reminder_exam(exam)
        exam.is_published = False
        exam.save(update_fields=["is_published"])
        with django_capture_on_commit_callbacks(execute=True):
            assert send_reminders(exam.pk, exam.opens_at.timestamp()) == 0
        assert emails == []

    def test_reminder_skipped_if_opens_at_changed(self, exam, student, emails, django_capture_on_commit_callbacks):
        from attempts.notices import send_reminders

        exam = self.reminder_exam(exam)
        scheduled_for = exam.opens_at.timestamp()
        exam.opens_at = exam.opens_at + timedelta(minutes=30)
        exam.save(update_fields=["opens_at"])
        with django_capture_on_commit_callbacks(execute=True):
            assert send_reminders(exam.pk, scheduled_for) == 0
        assert emails == []

    def test_reminder_skips_students_who_started(self, exam, student, emails, django_capture_on_commit_callbacks):
        from attempts.notices import send_reminders

        exam = self.reminder_exam(exam)
        ExamAttempt.objects.create(student=student, exam=exam, started_at=timezone.now())
        with django_capture_on_commit_callbacks(execute=True):
            assert send_reminders(exam.pk, exam.opens_at.timestamp()) == 0

    def test_submission_received_throttled_to_one_per_10_minutes(self, running_attempt, problem, emails,
                                                                 locmem_cache, django_capture_on_commit_callbacks):
        from attempts.notices import SUBMISSION_EMAIL_EVERY_SECONDS
        from attempts.services import submit_code

        assert SUBMISSION_EMAIL_EVERY_SECONDS == 10 * 60
        with django_capture_on_commit_callbacks(execute=True):
            for _ in range(3):
                submit_code(running_attempt, problem, "python", "print(input())", Submission.Kind.SUBMIT)
                Submission.objects.update(status=Submission.Status.FINISHED)
            submit_code(running_attempt, problem, "python", "print(input())", Submission.Kind.RUN)
        received = [email for email in emails if email.type == "submission_received"]
        assert len(received) == 1
        assert "Your result will be visible when your teacher releases results." in received[0].body
        # Once the 10 minutes are over (the cache key expired), the next Submit is emailed again.
        locmem_cache.clear()
        Submission.objects.update(status=Submission.Status.FINISHED)
        with django_capture_on_commit_callbacks(execute=True):
            submit_code(running_attempt, problem, "python", "print(input())", Submission.Kind.SUBMIT)
        assert len([email for email in emails if email.type == "submission_received"]) == 2

    def test_a_failed_email_does_not_fail_the_submit(self, running_attempt, problem, monkeypatch,
                                                     django_capture_on_commit_callbacks):
        from attempts.services import submit_code

        class BrokenTask:
            def delay(self, *args):
                raise RuntimeError("queue down")

        monkeypatch.setattr("notifications.emails.send_email_task", BrokenTask())
        with django_capture_on_commit_callbacks(execute=True):
            submission = submit_code(running_attempt, problem, "python", "print(1)", Submission.Kind.SUBMIT)
        assert submission.pk

    def test_subjects_have_no_line_breaks(self, exam, student, problem, emails, django_capture_on_commit_callbacks):
        from attempts.notices import notify_assigned, notify_autosubmitted, one_line, send_reminders

        assert one_line("A\r\nB\n\tC") == "A B C"
        exam = self.reminder_exam(exam)
        exam.title = "Line one\r\nBcc: evil@example.com\nLine three"
        exam.save(update_fields=["title"])
        problem.title = "Two\nlines"
        problem.save(update_fields=["title"])
        attempt = ExamAttempt.objects.create(student=student, exam=exam)
        submission = make_submission(attempt, problem, "print(1)", auto_submitted=True)
        with django_capture_on_commit_callbacks(execute=True):
            notify_assigned(exam)
            send_reminders(exam.pk, exam.opens_at.timestamp())
            notify_autosubmitted(attempt, [submission])
        Submission.objects.update(status=Submission.Status.FINISHED)
        exam.opens_at = timezone.now() - timedelta(minutes=5)
        exam.save(update_fields=["opens_at"])
        ExamAttempt.objects.filter(pk=attempt.pk).update(
            started_at=timezone.now(), ends_at=timezone.now() + timedelta(minutes=30))
        attempt.refresh_from_db()
        from attempts.services import submit_code

        with django_capture_on_commit_callbacks(execute=True):
            submit_code(attempt, problem, "python", "print(2)", Submission.Kind.SUBMIT)
        assert {email.type for email in emails} == {"test_assigned", "test_reminder", "submission_received"}
        assert len(emails) == 4
        for email in emails:
            assert "\n" not in email.subject and "\r" not in email.subject
            assert len(email.subject) <= 255

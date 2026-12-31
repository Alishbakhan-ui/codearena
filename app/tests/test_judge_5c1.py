"""
Task 5C-1: peak memory per test, the MLE rule, the memory formatter, the Run
rate limit and the friendly CSRF page. No Docker needed (the sandbox is never
started; outcomes are built by hand like in test_verdicts.py).
"""
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from judge.constants import Verdict
from judge.formatting import format_memory
from judge.judging import MLE_NEAR_LIMIT_PERCENT, explain_verdict, is_memory_limit_exceeded, runtime_verdict
from judge.runner import EXIT_SIGKILL, EXIT_SIGXCPU, RunOutcome, _make_outcome, _parse_timer_report, _Streams

NONCE = "0123456789abcdef0123456789abcdef"
TIME_LIMIT_MS = 2000
MEMORY_LIMIT_MB = 256
LIMIT_KB = MEMORY_LIMIT_MB * 1024


def outcome(**changes):
    values = dict(stdout=b"", stderr=b"", exit_code=0, time_ms=10, cpu_measured=True, timed_out=False,
                  oom_killed=False, output_exceeded=False)
    values.update(changes)
    return RunOutcome(**values)


# --- 1. The timer report: new memory field ------------------------------------------

class TestTimerReportMemory:
    def test_new_line_with_memory_field(self):
        line = f"\nCODEARENA-TIMER {NONCE} 41234 812345 0 0 40000 1234 3 7 18452\n".encode()
        parsed = _parse_timer_report(b"stderr text" + line, NONCE)
        assert parsed is not None
        assert parsed.memory_kb == 18452
        # The existing fields are unchanged and in the same place.
        assert parsed.cpu_ms == 41
        assert parsed.wall_ms == 812
        assert parsed.exit_code == 0
        assert parsed.user_ms == 40
        assert parsed.sys_ms == 1
        assert parsed.major_faults == 3
        assert parsed.involuntary_switches == 7
        assert parsed.length == len(line)

    def test_old_line_without_memory_is_memory_zero(self):
        # An older runner image (9 fields): no error, memory 0.
        line = f"\nCODEARENA-TIMER {NONCE} 41234 812345 0 0 40000 1234 3 7\n".encode()
        parsed = _parse_timer_report(line, NONCE)
        assert parsed is not None
        assert parsed.memory_kb == 0
        assert parsed.involuntary_switches == 7

    def test_oldest_five_field_line_is_memory_zero(self):
        line = f"\nCODEARENA-TIMER {NONCE} 41234 812345 0 0\n".encode()
        parsed = _parse_timer_report(line, NONCE)
        assert parsed is not None
        assert parsed.memory_kb == 0

    def test_memory_reaches_the_outcome_and_the_report_stays_hidden(self):
        line = f"\nCODEARENA-TIMER {NONCE} 41234 812345 0 0 40000 1234 3 7 2048\n".encode()
        streams = _Streams()
        streams.stderr += line
        streams.stderr_total = len(line)
        streams.stderr_tail += line
        report = _parse_timer_report(line, NONCE)
        result = _make_outcome(streams, {}, report, {"docker_start_ms": 0, "wall_ms": 900, "report_note": "found"})
        assert result.memory_kb == 2048
        assert result.stderr == b""

    def test_no_report_means_memory_zero(self):
        streams = _Streams()
        result = _make_outcome(streams, {"ExitCode": 137}, None, {"docker_start_ms": 0, "wall_ms": 50, "report_note": "-"})
        assert result.memory_kb == 0


# --- 2. The MLE rule ---------------------------------------------------------------------

NEAR_LIMIT_KB = LIMIT_KB * MLE_NEAR_LIMIT_PERCENT // 100 + 1  # Just over 90 %.
LOW_KB = LIMIT_KB // 4  # 25 %.


class TestMemoryLimitRule:
    def test_pure_function(self):
        assert is_memory_limit_exceeded(True, False, 0, MEMORY_LIMIT_MB) is True
        assert is_memory_limit_exceeded(False, True, NEAR_LIMIT_KB, MEMORY_LIMIT_MB) is True
        assert is_memory_limit_exceeded(False, True, LOW_KB, MEMORY_LIMIT_MB) is False
        assert is_memory_limit_exceeded(False, False, LIMIT_KB, MEMORY_LIMIT_MB) is False  # Not stopped for time.
        assert is_memory_limit_exceeded(False, True, 0, MEMORY_LIMIT_MB) is False  # Not measured.
        assert is_memory_limit_exceeded(False, True, LIMIT_KB, None) is False  # No limit given.

    def test_exactly_90_percent_is_mle(self):
        exactly = LIMIT_KB * 90 / 100  # 235929.6 KB
        assert is_memory_limit_exceeded(False, True, int(exactly) + 1, MEMORY_LIMIT_MB) is True
        assert is_memory_limit_exceeded(False, True, int(exactly), MEMORY_LIMIT_MB) is False

    def test_oom_killed_is_mle(self):
        result = runtime_verdict(outcome(oom_killed=True, exit_code=137), TIME_LIMIT_MS, MEMORY_LIMIT_MB)
        assert result == Verdict.MEMORY_LIMIT_EXCEEDED

    @pytest.mark.parametrize("stop", [
        dict(exit_code=EXIT_SIGXCPU),  # CPU limit signal.
        dict(time_ms=TIME_LIMIT_MS + 500, exit_code=EXIT_SIGKILL),  # Hard CPU limit.
        dict(time_ms=6000, timer_wall_ms=6000, wall_backstop=True, exit_code=EXIT_SIGKILL),  # Backstop.
    ])
    def test_time_stop_near_the_memory_limit_is_mle(self, stop):
        verdict, rule = explain_verdict(outcome(memory_kb=NEAR_LIMIT_KB, **stop), TIME_LIMIT_MS, MEMORY_LIMIT_MB)
        assert verdict == Verdict.MEMORY_LIMIT_EXCEEDED
        assert "stopped for time" in rule

    @pytest.mark.parametrize("stop", [
        dict(exit_code=EXIT_SIGXCPU),
        dict(time_ms=TIME_LIMIT_MS + 500, exit_code=EXIT_SIGKILL),
        dict(time_ms=6000, timer_wall_ms=6000, wall_backstop=True, exit_code=EXIT_SIGKILL),
    ])
    def test_time_stop_with_little_memory_is_tle(self, stop):
        result = runtime_verdict(outcome(memory_kb=LOW_KB, **stop), TIME_LIMIT_MS, MEMORY_LIMIT_MB)
        assert result == Verdict.TIME_LIMIT_EXCEEDED

    def test_unmeasured_memory_keeps_tle(self):
        # Older runner image: memory 0, so the old verdict stays.
        result = runtime_verdict(outcome(exit_code=EXIT_SIGXCPU, memory_kb=0), TIME_LIMIT_MS, MEMORY_LIMIT_MB)
        assert result == Verdict.TIME_LIMIT_EXCEEDED

    def test_without_a_memory_limit_the_old_verdict_stays(self):
        assert runtime_verdict(outcome(exit_code=EXIT_SIGXCPU, memory_kb=LIMIT_KB), TIME_LIMIT_MS) == (
            Verdict.TIME_LIMIT_EXCEEDED
        )

    def test_normal_end_is_still_compared(self):
        # High memory but it ended normally in time: AC / WA is decided by the output, as before.
        assert runtime_verdict(outcome(memory_kb=NEAR_LIMIT_KB), TIME_LIMIT_MS, MEMORY_LIMIT_MB) is None
        assert runtime_verdict(outcome(memory_kb=LOW_KB), TIME_LIMIT_MS, MEMORY_LIMIT_MB) is None

    def test_other_verdicts_unchanged(self):
        assert runtime_verdict(outcome(exit_code=1, memory_kb=NEAR_LIMIT_KB), TIME_LIMIT_MS, MEMORY_LIMIT_MB) == (
            Verdict.RUNTIME_ERROR
        )
        assert runtime_verdict(outcome(output_exceeded=True, exit_code=137), TIME_LIMIT_MS, MEMORY_LIMIT_MB) == (
            Verdict.OUTPUT_LIMIT_EXCEEDED
        )
        assert runtime_verdict(outcome(exit_code=EXIT_SIGKILL), TIME_LIMIT_MS, MEMORY_LIMIT_MB) == (
            Verdict.MEMORY_LIMIT_EXCEEDED
        )

    def test_accepted_and_wrong_answer_unchanged(self):
        from judge import judging

        problem = SimpleNamespace(pk=1, time_limit_ms=TIME_LIMIT_MS, memory_limit_mb=MEMORY_LIMIT_MB,
                                  comparison_mode="exact", float_tolerance=0)
        cases = [SimpleNamespace(order=1, input_data="1\n", expected_output="1\n"),
                 SimpleNamespace(order=2, input_data="2\n", expected_output="2\n")]
        outcomes = [outcome(stdout=b"1\n", memory_kb=900), outcome(stdout=b"wrong\n", memory_kb=1500)]

        class FakeSandbox:
            def __init__(self, *args):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def compile(self):
                return SimpleNamespace(ok=True, output="")

            def run(self, stdin_text):
                return outcomes.pop(0)

        original = judging.Sandbox
        judging.Sandbox = FakeSandbox
        try:
            evaluation = judging.evaluate_code("python", "print(input())", problem, cases)
        finally:
            judging.Sandbox = original
        assert [result.verdict for result in evaluation.results] == [Verdict.ACCEPTED, Verdict.WRONG_ANSWER]
        assert [result.memory_kb for result in evaluation.results] == [900, 1500]


# --- 3. The memory formatter ---------------------------------------------------------------

class TestFormatMemory:
    @pytest.mark.parametrize("kb, text", [
        (1, "1 KB"),
        (512, "512 KB"),
        (1023, "1023 KB"),
        (1024, "1.0 MB"),
        (12595, "12.3 MB"),
        (262144, "256.0 MB"),
    ])
    def test_kb_and_mb(self, kb, text):
        assert format_memory(kb) == text

    @pytest.mark.parametrize("kb", [0, None, -5, "x"])
    def test_not_measured(self, kb):
        assert format_memory(kb) == "–"

    def test_template_filter(self):
        from django.template import Context, Template

        rendered = Template("{% load judge_ui %}{{ value|memory }}").render(Context({"value": 2048}))
        assert rendered == "2.0 MB"


# --- 4. The Run rate limit ---------------------------------------------------------------------

# 15 s into an hour (and into its first minute), so all windows below stay in one hour.
START = 3600 * 500 + 15


@pytest.fixture
def locmem_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                   "LOCATION": "codearena-test-5c1"}}
    settings.RUN_RATE_LIMIT_PER_MINUTE = 10
    settings.RUN_RATE_LIMIT_PER_HOUR = 30
    from django.core.cache import cache

    from core.platform import clear_platform_settings_cache

    cache.clear()
    clear_platform_settings_cache()  # No settings row cached by an earlier test.
    yield cache
    cache.clear()
    clear_platform_settings_cache()


@pytest.mark.django_db  # The limits come from PlatformSettings (core.platform.run_rate_limits).
class TestRunRateLimit:
    def test_ten_allowed_the_eleventh_refused(self, locmem_cache):
        from judge.ratelimit import take_run_slot

        for _ in range(10):
            assert take_run_slot(1, now=START) == 0
        wait = take_run_slot(1, now=START)
        assert wait == 45  # The minute window ends 45 s later.

    def test_users_are_independent(self, locmem_cache):
        from judge.ratelimit import take_run_slot

        for _ in range(10):
            assert take_run_slot(1, now=START) == 0
        assert take_run_slot(1, now=START) > 0
        assert take_run_slot(2, now=START) == 0

    def test_next_minute_is_allowed_again(self, locmem_cache):
        from judge.ratelimit import take_run_slot

        for _ in range(10):
            take_run_slot(1, now=START)
        assert take_run_slot(1, now=START) > 0
        assert take_run_slot(1, now=START + 60) == 0

    def test_hour_limit_and_refused_runs_do_not_count(self, locmem_cache):
        from judge.ratelimit import take_run_slot

        for minute in range(3):
            for _ in range(10):
                assert take_run_slot(1, now=START + 60 * minute) == 0
            # Refused clicks in a full minute are not counted against the hour.
            assert take_run_slot(1, now=START + 60 * minute) > 0
        # 30 used this hour: refused until the hour ends.
        now = START + 60 * 3
        assert take_run_slot(1, now=now) == 3600 - 15 - 180

    def test_message(self):
        from judge.ratelimit import too_many_runs_message

        assert too_many_runs_message(12) == "Too many runs. Try again in 12 seconds."

    def test_server_refuses_without_creating_a_submission(self, locmem_cache, teacher, problem, monkeypatch):
        from judge import ratelimit
        from judge.models import Submission
        from judge.services import RunRateLimited, SubmissionRefused, create_submission

        monkeypatch.setattr(ratelimit, "time", SimpleNamespace(time=lambda: START))
        monkeypatch.setattr("judge.services.queue_submission", lambda submission_id: None)
        for _ in range(10):
            create_submission(teacher, problem, "python", "print(1)", Submission.Kind.RUN)
            # Finish it, so "one in progress per problem" does not refuse the next one.
            Submission.objects.update(status=Submission.Status.FINISHED)
        with pytest.raises(RunRateLimited) as refused:
            create_submission(teacher, problem, "python", "print(1)", Submission.Kind.RUN)
        assert isinstance(refused.value, SubmissionRefused)
        assert str(refused.value) == "Too many runs. Try again in 45 seconds."
        assert Submission.objects.count() == 10
        # Submit is not rate limited here.
        create_submission(teacher, problem, "python", "print(1)", Submission.Kind.SUBMIT)
        assert Submission.objects.filter(kind=Submission.Kind.SUBMIT).count() == 1

    def test_try_code_shows_the_message(self, locmem_cache, login, teacher, problem, monkeypatch):
        from judge import ratelimit
        from judge.models import Submission

        monkeypatch.setattr(ratelimit, "time", SimpleNamespace(time=lambda: START))
        monkeypatch.setattr("judge.services.queue_submission", lambda submission_id: None)
        client = login(teacher)
        url = reverse("try_code", args=[problem.pk])
        data = {"language": "python", "code": "print(1)", "custom_input": "", "kind": "run"}
        for _ in range(10):
            assert client.post(url, data).status_code == 302
            Submission.objects.update(status=Submission.Status.FINISHED)
        response = client.post(url, data)
        assert response.status_code == 429
        assert "Too many runs. Try again in 45 seconds." in response.content.decode()
        assert Submission.objects.count() == 10


# --- Hidden rows stay private: no memory value for them ---------------------------------------

def test_hidden_rows_carry_no_memory(student, problem, exam):
    from attempts.results import submission_status_data
    from judge.models import Submission
    from judge.models import TestResult as Result

    submission = Submission.objects.create(
        user=student, problem=problem, exam=exam, language="python", code="print(1)",
        status=Submission.Status.FINISHED, verdict="WA", passed_count=2, total_count=10, max_memory_kb=4096,
    )
    for case in problem.test_cases.all():
        Result.objects.create(submission=submission, test_case=case, is_hidden=case.is_hidden, verdict="AC",
                              memory_kb=4096)
    data = submission_status_data(submission)
    assert data["max_memory_kb"] == 4096
    for row in data["results"]:
        if row["hidden"]:
            assert set(row) == {"number", "custom", "hidden", "verdict", "time_ms"}
        else:
            assert row["memory_kb"] == 4096


# --- Strip: limit squares carry an icon ----------------------------------------------------------

def test_limit_cells_have_icons():
    from judge.strip import build_cells

    cells = build_cells([{"verdict": "TLE"}, {"verdict": "MLE", "hidden": True}, {"verdict": "OLE"}, {"verdict": "AC"}])
    assert [cell["icon"] for cell in cells] == ["clock", "cpu", "text-paragraph", ""]
    assert cells[1]["label"] == "Test 2, hidden, Memory Limit Exceeded"


# --- 5. The friendly CSRF failure page ----------------------------------------------------------

@pytest.mark.django_db
class TestCsrfFailure:
    def post_without_token(self, **headers):
        client = Client(enforce_csrf_checks=True)
        return client.post(reverse("login"), {"username": "x@test.local", "password": "x"}, **headers)

    def test_friendly_403_without_technical_details(self):
        response = self.post_without_token()
        assert response.status_code == 403
        text = response.content.decode()
        assert "This page expired. Please reload and try again." in text
        for technical in ("Traceback", "CSRF verification failed", "Reason given", "CSRF cookie not set",
                          "CSRF_FAILURE_VIEW", "DEBUG"):
            assert technical not in text

    def test_reload_link_goes_back_to_a_page_on_this_site(self):
        response = self.post_without_token(HTTP_REFERER="http://testserver/login")
        assert 'href="http://testserver/login"' in response.content.decode()

    def test_reload_link_never_goes_to_another_site(self):
        response = self.post_without_token(HTTP_REFERER="https://evil.example/phish")
        text = response.content.decode()
        assert "evil.example" not in text
        assert f'href="{reverse("home")}"' in text

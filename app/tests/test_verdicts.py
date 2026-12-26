"""How a program's ending becomes a verdict (judge/judging.py). No Docker needed."""
from types import SimpleNamespace

import pytest

from judge.constants import STORED_TEXT_LIMIT, Verdict
from judge.judging import explain_verdict, overall_verdict, runtime_verdict, storable_text
from judge.runner import EXIT_SIGKILL, EXIT_SIGXCPU, RunOutcome

LIMIT_MS = 2000


def outcome(**changes):
    values = dict(stdout=b"", stderr=b"", exit_code=0, time_ms=10, cpu_measured=True, timed_out=False,
                  oom_killed=False, output_exceeded=False)
    values.update(changes)
    return RunOutcome(**values)


class TestRuntimeVerdict:
    def test_normal_exit_has_no_runtime_verdict(self):
        assert runtime_verdict(outcome(), LIMIT_MS) is None

    def test_oom_killed(self):
        assert runtime_verdict(outcome(oom_killed=True, exit_code=137), LIMIT_MS) == Verdict.MEMORY_LIMIT_EXCEEDED

    def test_timed_out(self):
        assert runtime_verdict(outcome(timed_out=True, exit_code=137), LIMIT_MS) == Verdict.TIME_LIMIT_EXCEEDED

    def test_cpu_limit_signal(self):
        assert runtime_verdict(outcome(exit_code=EXIT_SIGXCPU), LIMIT_MS) == Verdict.TIME_LIMIT_EXCEEDED

    def test_slower_than_limit_even_if_it_finished(self):
        assert runtime_verdict(outcome(time_ms=LIMIT_MS + 1), LIMIT_MS) == Verdict.TIME_LIMIT_EXCEEDED

    def test_exactly_at_limit_is_fine(self):
        assert runtime_verdict(outcome(time_ms=LIMIT_MS), LIMIT_MS) is None

    def test_slow_start_up_is_not_counted(self):
        # The bug: only the CPU time counts, not container / interpreter start-up.
        assert runtime_verdict(outcome(time_ms=40), LIMIT_MS) is None

    def test_wall_time_alone_never_decides_tle(self):
        # Killed for output after a slow start: the wall time is over the limit,
        # but it is not CPU time, so the verdict stays OLE.
        result = runtime_verdict(outcome(time_ms=LIMIT_MS + 1500, cpu_measured=False,
                                         output_exceeded=True, exit_code=None), LIMIT_MS)
        assert result == Verdict.OUTPUT_LIMIT_EXCEEDED

    def test_hard_cpu_limit_sigkill_is_time_not_memory(self):
        # A program that ignores SIGXCPU is SIGKILLed at the hard CPU limit.
        result = runtime_verdict(outcome(time_ms=LIMIT_MS + 2000, exit_code=EXIT_SIGKILL), LIMIT_MS)
        assert result == Verdict.TIME_LIMIT_EXCEEDED

    def test_in_sandbox_wall_backstop_is_tle(self):
        # time.sleep(10): little CPU, killed by the timer at the backstop.
        result = runtime_verdict(outcome(time_ms=6000, timer_wall_ms=6000, wall_backstop=True,
                                         exit_code=EXIT_SIGKILL), LIMIT_MS)
        assert result == Verdict.TIME_LIMIT_EXCEEDED

    def test_slow_docker_wall_time_does_not_matter(self):
        # The bug: Docker took seconds, the program itself used 30 ms CPU.
        assert runtime_verdict(outcome(time_ms=30, wall_ms=9000, docker_start_ms=12000), LIMIT_MS) is None

    def test_explain_gives_the_rule(self):
        verdict, rule = explain_verdict(outcome(time_ms=LIMIT_MS + 1), LIMIT_MS)
        assert verdict == Verdict.TIME_LIMIT_EXCEEDED
        assert "CPU time" in rule

    def test_no_trusted_cpu_time_is_never_accepted(self):
        assert runtime_verdict(outcome(cpu_measured=False), LIMIT_MS) == Verdict.RUNTIME_ERROR

    def test_output_exceeded(self):
        assert runtime_verdict(outcome(output_exceeded=True, exit_code=137), LIMIT_MS) == Verdict.OUTPUT_LIMIT_EXCEEDED

    def test_plain_sigkill_means_memory(self):
        assert runtime_verdict(outcome(exit_code=EXIT_SIGKILL), LIMIT_MS) == Verdict.MEMORY_LIMIT_EXCEEDED

    @pytest.mark.parametrize("code", [1, 2, 139, 255])
    def test_nonzero_exit_is_runtime_error(self, code):
        assert runtime_verdict(outcome(exit_code=code), LIMIT_MS) == Verdict.RUNTIME_ERROR

    def test_memory_beats_time_when_both_apply(self):
        result = runtime_verdict(outcome(oom_killed=True, timed_out=True), LIMIT_MS)
        assert result == Verdict.MEMORY_LIMIT_EXCEEDED

    def test_time_beats_output_when_both_apply(self):
        result = runtime_verdict(outcome(timed_out=True, output_exceeded=True), LIMIT_MS)
        assert result == Verdict.TIME_LIMIT_EXCEEDED


class TestOverallVerdict:
    @staticmethod
    def results(*verdicts):
        return [SimpleNamespace(verdict=v) for v in verdicts]

    def test_all_accepted(self):
        assert overall_verdict(self.results("AC", "AC")) == Verdict.ACCEPTED

    def test_first_failure_wins(self):
        assert overall_verdict(self.results("AC", "WA", "TLE")) == Verdict.WRONG_ANSWER

    def test_empty_is_accepted(self):
        assert overall_verdict([]) == Verdict.ACCEPTED

    def test_blank_verdict_of_custom_input_is_ignored(self):
        assert overall_verdict(self.results("AC", "")) == Verdict.ACCEPTED


class TestStorableText:
    def test_short_text_unchanged(self):
        assert storable_text(b"hello") == "hello"

    def test_long_output_is_cut(self):
        text = storable_text(b"a" * (STORED_TEXT_LIMIT + 100))
        assert text.startswith("a" * STORED_TEXT_LIMIT)
        assert text.endswith("(cut)")
        assert len(text) < STORED_TEXT_LIMIT + 50

    def test_nul_characters_removed(self):
        assert "\x00" not in storable_text(b"a\x00b")

    def test_invalid_utf8_does_not_crash(self):
        assert "�" in storable_text(b"\xff\xfe")

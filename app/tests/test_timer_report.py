"""The CPU timer's report and the wall-clock backstop (judge/runner.py). No Docker needed."""
from judge.runner import _find_timer_report, _parse_timer_report, wall_backstop_ms, wall_backstop_seconds

NONCE = "0123456789abcdef0123456789abcdef"
OTHER = "fedcba9876543210fedcba9876543210"


def report(nonce=NONCE, cpu_us=41234, wall_us=812345, exit_code=0, wall_timeout=0):
    return f"\nCODEARENA-TIMER {nonce} {cpu_us} {wall_us} {exit_code} {wall_timeout}\n".encode()


class TestTimerReport:
    def test_valid_report(self):
        parsed = _parse_timer_report(b"some stderr" + report(), NONCE)
        assert parsed.cpu_ms == 41
        assert parsed.wall_ms == 812
        assert parsed.exit_code == 0
        assert parsed.wall_timeout is False
        assert parsed.length == len(report())

    def test_exit_code_of_signal(self):
        assert _parse_timer_report(report(exit_code=152), NONCE).exit_code == 152

    def test_wall_backstop_flag(self):
        parsed = _parse_timer_report(report(wall_us=6000123, exit_code=137, wall_timeout=1), NONCE)
        assert parsed.wall_timeout is True
        assert parsed.wall_ms == 6000

    def test_fake_report_with_wrong_nonce_is_ignored(self):
        assert _parse_timer_report(report(nonce=OTHER, cpu_us=1), NONCE) is None
        assert "wrong nonce" in _find_timer_report(report(nonce=OTHER), NONCE)[1]

    def test_report_must_be_at_the_very_end(self):
        assert _parse_timer_report(report() + b"more", NONCE) is None
        assert "not a valid one" in _find_timer_report(report() + b"more", NONCE)[1]

    def test_old_report_format_is_not_accepted(self):
        old = f"\nCODEARENA-TIMER {NONCE} 41234 0\n".encode()
        assert _parse_timer_report(old, NONCE) is None

    def test_no_report(self):
        assert _parse_timer_report(b"Traceback ...\n", NONCE) is None
        assert _parse_timer_report(b"", NONCE) is None
        assert _find_timer_report(b"", NONCE)[1] == "no CODEARENA-TIMER line at the end of stderr"

    def test_found_note(self):
        assert _find_timer_report(report(), NONCE)[1] == "found"

    def test_fake_report_before_the_real_one(self):
        data = report(nonce=OTHER, cpu_us=1) + report(cpu_us=2500000)
        assert _parse_timer_report(data, NONCE).cpu_ms == 2500


class TestReportFromTheField:
    # The exact report line that judge_selftest printed on the overloaded laptop.
    LINE = b"\nCODEARENA-TIMER 9780e676f55dfea0c47877060535f093 3468063 6047984 137 1\n"
    NONCE = "9780e676f55dfea0c47877060535f093"

    def test_fields_and_units(self):
        parsed = _parse_timer_report(self.LINE, self.NONCE)
        assert parsed is not None
        assert parsed.cpu_ms == 3468  # Field 2: CPU in microseconds.
        assert parsed.wall_ms == 6047  # Field 3: wall in microseconds.
        assert parsed.exit_code == 137
        assert parsed.wall_timeout is True
        assert parsed.user_ms is None  # Older 5-field line: no diagnostics.
        assert parsed.length == len(self.LINE)

    def test_cpu_is_kept_when_the_backstop_decided(self):
        # "CPU ?" bug: after the backstop the shown time is the wall time,
        # but the CPU time must still be available (outcome.cpu_ms).
        from judge.runner import _make_outcome, _Streams

        streams = _Streams()
        streams.stderr += self.LINE
        streams.stderr_total = len(self.LINE)
        streams.stderr_tail += self.LINE
        report = _parse_timer_report(self.LINE, self.NONCE)
        outcome = _make_outcome(streams, {}, report, {"docker_start_ms": 0, "wall_ms": 7688, "report_note": "found"})
        assert outcome.cpu_ms == 3468
        assert outcome.time_ms == 6047
        assert outcome.wall_backstop is True
        assert outcome.stderr == b""  # The report is not shown to the student.

    def test_new_format_with_diagnostics(self):
        line = (b"\nCODEARENA-TIMER 9780e676f55dfea0c47877060535f093 3468063 6047984 137 1 "
                b"468063 3000000 412 9001\n")
        parsed = _parse_timer_report(line, self.NONCE)
        assert parsed.cpu_ms == 3468
        assert parsed.user_ms == 468
        assert parsed.sys_ms == 3000
        assert parsed.major_faults == 412
        assert parsed.involuntary_switches == 9001

    def test_partial_diagnostics_are_rejected(self):
        line = b"\nCODEARENA-TIMER 9780e676f55dfea0c47877060535f093 3468063 6047984 137 1 468063\n"
        assert _parse_timer_report(line, self.NONCE) is None


class TestWallBackstop:
    def test_small_limit_gets_three_extra_seconds(self):
        assert wall_backstop_seconds(1000) == 4.0
        assert wall_backstop_ms(1000) == 4000

    def test_large_limit_gets_three_times(self):
        assert wall_backstop_seconds(2000) == 6.0
        assert wall_backstop_seconds(5000) == 15.0

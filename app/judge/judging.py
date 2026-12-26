"""
Judging code against test cases: runs it in the sandbox, decides a verdict
for every test case and compares outputs (outside the sandbox).

Shared by the submission task and the reference check. Runs in the worker.
"""
import logging
from dataclasses import dataclass

from .compare import compare
from .constants import STORED_TEXT_LIMIT, Verdict
from .runner import EXIT_SIGKILL, EXIT_SIGXCPU, Sandbox

logger = logging.getLogger(__name__)


@dataclass
class CaseResult:
    test_case: object  # problems.TestCase, or None for the custom input.
    is_custom_input: bool
    verdict: str  # "" for a custom input run that ended normally (nothing to compare with).
    time_ms: int
    exit_code: int | None
    output: str  # Already cut to STORED_TEXT_LIMIT.
    stderr: str  # Already cut to STORED_TEXT_LIMIT.


@dataclass
class Evaluation:
    compiled: bool
    compile_output: str
    results: list


def storable_text(raw_bytes, limit=STORED_TEXT_LIMIT):
    """Bytes from the program -> text that is safe to save: at most `limit` bytes, no NUL characters."""
    text = raw_bytes[:limit].decode("utf-8", errors="replace")  # Invalid bytes become "�".
    # PostgreSQL text columns cannot hold the NUL character.
    text = text.replace("\x00", "�")
    if len(raw_bytes) > limit:
        text += "\n... (cut)"
    return text


def runtime_verdict(outcome, time_limit_ms):
    """
    The verdict decided by HOW the program ended, or None if it ended
    normally (then its output is compared). See explain_verdict.
    """
    return explain_verdict(outcome, time_limit_ms)[0]


def explain_verdict(outcome, time_limit_ms):
    """
    (verdict or None, the rule that decided it). Checked in this order:
    MLE, TLE, OLE, RE; None means "ended normally: compare the output".

    The time limit applies to the program's CPU time (user + system),
    measured inside the sandbox by codearena-timer, so container and
    interpreter start-up on a slow machine never cause a TLE. A wall time
    (cpu_measured False: we killed it, or the timer was killed) never decides
    TLE by itself; only the backstops do.
    """
    if outcome.oom_killed:
        return Verdict.MEMORY_LIMIT_EXCEEDED, "MLE: Docker reports OOMKilled"
    if outcome.wall_backstop:
        return Verdict.TIME_LIMIT_EXCEEDED, (
            f"TLE: in-sandbox wall-clock backstop ({outcome.timer_wall_ms} ms wall since the program started)"
        )
    if outcome.timed_out:
        return Verdict.TIME_LIMIT_EXCEEDED, "TLE: still running at the worker's last-resort deadline"
    if outcome.exit_code == EXIT_SIGXCPU:
        return Verdict.TIME_LIMIT_EXCEEDED, "TLE: CPU limit signal SIGXCPU (ulimit -t soft limit)"
    if outcome.cpu_measured and outcome.time_ms > time_limit_ms:
        # Also covers the hard CPU limit's SIGKILL (a program that ignored SIGXCPU).
        return Verdict.TIME_LIMIT_EXCEEDED, f"TLE: CPU time {outcome.time_ms} ms > limit {time_limit_ms} ms"
    if outcome.output_exceeded:
        return Verdict.OUTPUT_LIMIT_EXCEEDED, "OLE: stdout over the output limit"
    if outcome.exit_code == EXIT_SIGKILL:
        # Killed with SIGKILL, and not by us (we only kill for time or output,
        # handled above): that is the kernel's out-of-memory killer, which
        # Docker does not always report as OOMKilled.
        return Verdict.MEMORY_LIMIT_EXCEEDED, "MLE: killed by SIGKILL (out-of-memory killer)"
    if outcome.exit_code != 0:
        # Non-zero exit code or killed by a signal (e.g. segfault).
        return Verdict.RUNTIME_ERROR, f"RE: exit code {outcome.exit_code}"
    if not outcome.cpu_measured:
        # Defensive: no trusted CPU time (the timer was killed), never Accepted.
        return Verdict.RUNTIME_ERROR, "RE: no trusted CPU time (no timer report)"
    return None, f"ended normally, CPU time {outcome.time_ms} ms <= limit {time_limit_ms} ms: output compared"


def log_run(label, outcome, verdict, rule):
    """One INFO line per test run in the worker log: everything that decided the verdict."""
    logger.info(
        "%s: verdict %s (%s) | timer report: %s | CPU %s ms (user %s, system %s) | "
        "wall in sandbox %s ms | wall seen by worker %s ms | Docker create+start %s ms | "
        "major page faults %s | involuntary switches %s | exit code %s | "
        "oom %s | output limit %s | worker deadline hit %s",
        label, verdict or "-", rule, outcome.report_note,
        _or_unknown(outcome.cpu_ms), _or_unknown(outcome.user_ms), _or_unknown(outcome.sys_ms),
        _or_unknown(outcome.timer_wall_ms), outcome.wall_ms, outcome.docker_start_ms,
        _or_unknown(outcome.major_faults), _or_unknown(outcome.involuntary_switches), outcome.exit_code,
        outcome.oom_killed, outcome.output_exceeded, outcome.timed_out,
    )


def _or_unknown(value):
    return "?" if value is None else value


def evaluate_code(language, code, problem, test_cases, custom_input=None, stop_on_first_fail=False):
    """
    Compile once, then run every test case in its own fresh container.
    Raises runner.RunnerError if Docker fails (the caller retries or reports IE).
    """
    with Sandbox(language, code, problem.time_limit_ms, problem.memory_limit_mb) as sandbox:
        compiled = sandbox.compile()
        if not compiled.ok:
            return Evaluation(compiled=False, compile_output=compiled.output, results=[])

        results = []
        for test_case in test_cases:
            outcome = sandbox.run(test_case.input_data)
            verdict, rule = explain_verdict(outcome, problem.time_limit_ms)
            if verdict is None:
                actual = outcome.stdout.decode("utf-8", errors="replace")
                matches = compare(actual, test_case.expected_output, problem.comparison_mode, problem.float_tolerance)
                verdict = Verdict.ACCEPTED if matches else Verdict.WRONG_ANSWER
                rule += " -> matches" if matches else " -> differs"
            log_run(f"Problem {problem.pk} test #{test_case.order} ({language})", outcome, verdict, rule)
            results.append(_case_result(test_case, verdict, outcome))
            if stop_on_first_fail and verdict != Verdict.ACCEPTED:
                break

        if custom_input is not None:
            outcome = sandbox.run(custom_input)
            verdict, rule = explain_verdict(outcome, problem.time_limit_ms)
            verdict = verdict or ""
            log_run(f"Problem {problem.pk} custom input ({language})", outcome, verdict, rule)
            results.append(_case_result(None, verdict, outcome))

    return Evaluation(compiled=True, compile_output=compiled.output, results=results)


def _case_result(test_case, verdict, outcome):
    return CaseResult(
        test_case=test_case,
        is_custom_input=test_case is None,
        verdict=verdict,
        time_ms=outcome.time_ms,
        exit_code=outcome.exit_code,
        output=storable_text(outcome.stdout),
        stderr=storable_text(outcome.stderr),
    )


def overall_verdict(results):
    """The first verdict that is not Accepted, or Accepted if there is none."""
    for result in results:
        if result.verdict and result.verdict != Verdict.ACCEPTED:
            return result.verdict
    return Verdict.ACCEPTED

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
    memory_kb: int  # Peak memory in KB; 0 = not measured.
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


def runtime_verdict(outcome, time_limit_ms, memory_limit_mb=None):
    """
    The verdict decided by HOW the program ended, or None if it ended
    normally (then its output is compared). See explain_verdict.
    """
    return explain_verdict(outcome, time_limit_ms, memory_limit_mb)[0]


# A program stopped for time while using at least this share of its memory
# limit is given MLE, not TLE (see is_memory_limit_exceeded).
MLE_NEAR_LIMIT_PERCENT = 90


def is_memory_limit_exceeded(oom_killed, stopped_for_time, peak_memory_kb, memory_limit_mb):
    """
    The MLE rule. MLE if
    - the container was OOMKilled, or
    - the program was stopped for time (CPU limit, SIGXCPU, the in-sandbox
      wall-clock backstop or the worker's deadline) AND its peak memory was
      at least MLE_NEAR_LIMIT_PERCENT (90 %) of the problem's memory limit.

    WHY the second case: on a machine with little free RAM, a program that
    keeps allocating does not always reach the memory limit first. Swap is
    off (memory limit = swap limit), so near the limit the kernel keeps
    evicting the program's own pages (its code, the interpreter, libraries)
    and reading them back from disk. The program crawls (thrashing) and runs
    into the CPU limit or the wall-clock backstop before the OOM killer
    acts, so it used to get TLE. That sent students looking for a slow
    algorithm when the real problem was memory. A program that was stopped
    for time while using (almost) all of its memory is out of memory.

    peak_memory_kb 0 means "not measured" (no timer report, or an older
    runner image): then the old verdict (TLE) stays. Pure function: no I/O.
    """
    if oom_killed:
        return True
    if not stopped_for_time or not memory_limit_mb or not peak_memory_kb or peak_memory_kb <= 0:
        return False
    # Integer maths: peak_kb / (limit_mb * 1024) >= 90 / 100.
    return peak_memory_kb * 100 >= memory_limit_mb * 1024 * MLE_NEAR_LIMIT_PERCENT


def _time_stop_rule(outcome, time_limit_ms):
    """Why the program was stopped for time (the TLE checks, in their old order), or None."""
    if outcome.wall_backstop:
        return f"in-sandbox wall-clock backstop ({outcome.timer_wall_ms} ms wall since the program started)"
    if outcome.timed_out:
        return "still running at the worker's last-resort deadline"
    if outcome.exit_code == EXIT_SIGXCPU:
        return "CPU limit signal SIGXCPU (ulimit -t soft limit)"
    if outcome.cpu_measured and outcome.time_ms > time_limit_ms:
        # Also covers the hard CPU limit's SIGKILL (a program that ignored SIGXCPU).
        return f"CPU time {outcome.time_ms} ms > limit {time_limit_ms} ms"
    return None


def explain_verdict(outcome, time_limit_ms, memory_limit_mb=None):
    """
    (verdict or None, the rule that decided it). Checked in this order:
    MLE, TLE, OLE, RE; None means "ended normally: compare the output".

    The time limit applies to the program's CPU time (user + system),
    measured inside the sandbox by codearena-timer, so container and
    interpreter start-up on a slow machine never cause a TLE. A wall time
    (cpu_measured False: we killed it, or the timer was killed) never decides
    TLE by itself; only the backstops do.

    memory_limit_mb (optional): with it, a program stopped for time near its
    memory limit is MLE instead of TLE (is_memory_limit_exceeded). Without
    it the verdicts are exactly as before.
    """
    if outcome.oom_killed:
        return Verdict.MEMORY_LIMIT_EXCEEDED, "MLE: Docker reports OOMKilled"
    time_rule = _time_stop_rule(outcome, time_limit_ms)
    if time_rule is not None:
        peak_kb = getattr(outcome, "memory_kb", 0) or 0
        if is_memory_limit_exceeded(outcome.oom_killed, True, peak_kb, memory_limit_mb):
            return Verdict.MEMORY_LIMIT_EXCEEDED, (
                f"MLE: stopped for time ({time_rule}) at peak memory {peak_kb} KB, "
                f">= {MLE_NEAR_LIMIT_PERCENT}% of the {memory_limit_mb} MB limit"
            )
        return Verdict.TIME_LIMIT_EXCEEDED, f"TLE: {time_rule}"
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
        "%s: verdict %s (%s) | timer report: %s | CPU %s ms (user %s, system %s) | peak memory %s KB | "
        "wall in sandbox %s ms | wall seen by worker %s ms | Docker create+start %s ms | "
        "major page faults %s | involuntary switches %s | exit code %s | "
        "oom %s | output limit %s | worker deadline hit %s",
        label, verdict or "-", rule, outcome.report_note,
        _or_unknown(outcome.cpu_ms), _or_unknown(outcome.user_ms), _or_unknown(outcome.sys_ms),
        getattr(outcome, "memory_kb", 0) or "?", _or_unknown(outcome.timer_wall_ms), outcome.wall_ms, outcome.docker_start_ms,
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
            verdict, rule = explain_verdict(outcome, problem.time_limit_ms, problem.memory_limit_mb)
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
            verdict, rule = explain_verdict(outcome, problem.time_limit_ms, problem.memory_limit_mb)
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
        memory_kb=getattr(outcome, "memory_kb", 0) or 0,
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

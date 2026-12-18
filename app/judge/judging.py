"""
Judging code against test cases: runs it in the sandbox, decides a verdict
for every test case and compares outputs (outside the sandbox).

Shared by the submission task and the reference check. Runs in the worker.
"""
from dataclasses import dataclass

from .compare import compare
from .constants import STORED_TEXT_LIMIT, Verdict
from .runner import EXIT_SIGKILL, EXIT_SIGXCPU, Sandbox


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
    normally (then its output is compared). Checked in this order.
    """
    if outcome.oom_killed:
        return Verdict.MEMORY_LIMIT_EXCEEDED
    if outcome.timed_out or outcome.exit_code == EXIT_SIGXCPU or outcome.time_ms > time_limit_ms:
        return Verdict.TIME_LIMIT_EXCEEDED
    if outcome.output_exceeded:
        return Verdict.OUTPUT_LIMIT_EXCEEDED
    if outcome.exit_code == EXIT_SIGKILL:
        # Killed with SIGKILL, and not by us (we only kill for time or output,
        # handled above): that is the kernel's out-of-memory killer, which
        # Docker does not always report as OOMKilled.
        return Verdict.MEMORY_LIMIT_EXCEEDED
    if outcome.exit_code != 0:
        return Verdict.RUNTIME_ERROR  # Non-zero exit code or killed by a signal (e.g. segfault).
    return None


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
            verdict = runtime_verdict(outcome, problem.time_limit_ms)
            if verdict is None:
                actual = outcome.stdout.decode("utf-8", errors="replace")
                matches = compare(actual, test_case.expected_output, problem.comparison_mode, problem.float_tolerance)
                verdict = Verdict.ACCEPTED if matches else Verdict.WRONG_ANSWER
            results.append(_case_result(test_case, verdict, outcome))
            if stop_on_first_fail and verdict != Verdict.ACCEPTED:
                break

        if custom_input is not None:
            outcome = sandbox.run(custom_input)
            verdict = runtime_verdict(outcome, problem.time_limit_ms) or ""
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

"""
The AI test case helper (Task 6, item 7), on a problem's Test cases tab.

1. The teacher presses "Suggest test cases with AI" (problem owner or admin).
2. In the worker (judge/tasks.py suggest_test_cases_task), the AI suggests
   up to 10 INPUTS from the statement, formats, constraints and PUBLIC
   examples only (judge/ai_judge/testcases.py). Hidden test cases are never
   sent.
3. The REFERENCE SOLUTION runs every input in the normal sandbox
   (judging.evaluate_code). Its output is the expected output: the AI never
   provides one. Inputs where the reference fails, runs out of time or memory,
   or prints too much are discarded, with the reason.
4. The teacher reviews the table and presses "Add selected". Only then are
   TestCase rows created (weight 1), audited as "ai_test_cases_added".
"""
import logging
from datetime import timedelta
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone

from core.audit import record
from core.models import AuditLog
from core.platform import is_ai_judge_enabled, is_language_enabled, language_disabled_message
from problems.models import TestCase
from problems.services import next_test_case_order

from .ai_judge.client import AIError, get_config, is_ai_configured
from .ai_judge.schema import AIResponseError
from .ai_judge.testcases import MAX_INPUT_CHARS, PROMPT_VERSION, build_testcase_messages, suggest_inputs
from .ai_review import AI_MAX_RETRIES, ERROR_INTERNAL, ERROR_INVALID, RETRY, SKIP_NOT_CONFIGURED, SKIP_SWITCHED_OFF
from .constants import STORED_TEXT_LIMIT, Verdict
from .judging import evaluate_code
from .models import AITestCaseRequest

logger = logging.getLogger(__name__)

CUT_SUFFIX = "\n... (cut)"  # Added by judging.storable_text when an output was too long.
DISCARDED_INPUT_SHOWN = 2000  # Characters of a discarded input kept for the table.
STILL_RUNNING_FOR = timedelta(minutes=10)

NEEDS_REFERENCE = "Add a reference solution first: it computes the expected outputs."
ERROR_QUEUE = "Could not start: the job queue is not available."
ERROR_NO_REFERENCE = "The reference solution was removed. Add one and try again."
ERROR_RUNNER = "The reference solution could not be run (a problem with the sandbox). Try again later."

VERDICT_REASONS = {
    Verdict.TIME_LIMIT_EXCEEDED: "The reference solution ran out of time on this input.",
    Verdict.MEMORY_LIMIT_EXCEEDED: "The reference solution ran out of memory on this input.",
    Verdict.OUTPUT_LIMIT_EXCEEDED: "The reference solution printed too much output.",
    Verdict.RUNTIME_ERROR: "The reference solution crashed (runtime error) on this input.",
}


class AIHelperRefused(Exception):
    """Nothing was started or saved. The message is shown to the teacher."""


def availability_reason(problem):
    """Why the helper cannot run for this problem right now, or ""."""
    reference = getattr(problem, "reference_solution", None)
    if reference is None:
        return NEEDS_REFERENCE
    if not is_language_enabled(reference.language):
        return language_disabled_message(reference.language)
    if not is_ai_judge_enabled():
        return SKIP_SWITCHED_OFF
    if not is_ai_configured():
        return SKIP_NOT_CONFIGURED
    return ""


def latest_request(problem):
    return AITestCaseRequest.objects.filter(problem=problem).first()


def is_running(item, now=None):
    now = now or timezone.now()
    return item is not None and item.status == AITestCaseRequest.Status.PENDING and \
        item.created_at >= now - STILL_RUNNING_FOR


def helper_context(problem, can_edit):
    """The problem page's "Suggest test cases with AI" part (owner or admin only: it holds test data)."""
    if not can_edit:
        return {}
    item = latest_request(problem)
    return {
        "ai_cases": item,
        "ai_cases_running": is_running(item),
        "ai_cases_blocker": availability_reason(problem),
    }


def start_suggestions(problem, user):
    """Create a request and queue it. Raises AIHelperRefused."""
    reason = availability_reason(problem)
    if reason:
        raise AIHelperRefused(reason)
    if is_running(latest_request(problem)):
        raise AIHelperRefused("The AI is already suggesting test cases for this problem. Wait until it has finished.")
    config = get_config()
    item = AITestCaseRequest.objects.create(
        problem=problem, requested_by=user, prompt_version=PROMPT_VERSION,
        provider=config.provider[:20], model=config.model[:100],
    )
    transaction.on_commit(lambda: queue_suggestions(item.pk))
    return item


def queue_suggestions(request_id):
    from .tasks import suggest_test_cases_task

    try:
        suggest_test_cases_task.delay(request_id)
    except Exception:
        logger.exception("Could not queue AI test case request %s", request_id)
        finish_failed(request_id, ERROR_QUEUE)


def finish_failed(request_id, message):
    AITestCaseRequest.objects.filter(pk=request_id, status=AITestCaseRequest.Status.PENDING).update(
        status=AITestCaseRequest.Status.FAILED, error_message=message[:300], finished_at=timezone.now()
    )


def _key(text):
    """Inputs that differ only in line endings or trailing spaces are the same input."""
    lines = [line.rstrip() for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _discard(discarded, item, reason):
    discarded.append({"input": item["input"][:DISCARDED_INPUT_SHOWN], "ai_reason": item["reason"], "reason": reason})


def compute_expected(problem, reference, suggestions, evaluate=None):
    """
    Run the reference solution on each suggested input (in the sandbox).
    Returns (rows [{"input", "expected", "reason"}], discarded [{"input", "ai_reason", "reason"}]).
    Raises runner.RunnerError if Docker fails (the task retries).
    """
    evaluate = evaluate or evaluate_code
    existing = {_key(text) for text in problem.test_cases.values_list("input_data", flat=True)}
    seen, candidates, discarded = set(), [], []
    for item in suggestions:
        text = item["input"]
        if text and not text.endswith("\n"):
            text += "\n"
        item = {"input": text, "reason": item["reason"]}
        key = _key(text)
        if len(text) > MAX_INPUT_CHARS:
            _discard(discarded, item, "The input is longer than 10,000 characters.")
        elif key in existing:
            _discard(discarded, item, "Same input as an existing test case.")
        elif key in seen:
            _discard(discarded, item, "Same input as another suggestion.")
        else:
            seen.add(key)
            candidates.append(item)
    if not candidates:
        return [], discarded

    # Stand-ins for TestCase: evaluate_code only reads these attributes. The
    # expected output is unknown (that is the point), so a normal ending is
    # "AC" or "WA" and both mean "ran fine".
    cases = [SimpleNamespace(input_data=item["input"], expected_output="", order=number, is_hidden=True)
             for number, item in enumerate(candidates, 1)]
    evaluation = evaluate(reference.language, reference.code, problem, cases)
    if not evaluation.compiled:
        for item in candidates:
            _discard(discarded, item, "The reference solution does not compile.")
        return [], discarded

    results = {id(result.test_case): result for result in evaluation.results}
    rows = []
    for case, item in zip(cases, candidates):
        result = results.get(id(case))
        if result is None:
            _discard(discarded, item, "The reference solution did not run this input.")
        elif result.verdict not in (Verdict.ACCEPTED, Verdict.WRONG_ANSWER):
            _discard(discarded, item, VERDICT_REASONS.get(result.verdict, "The reference solution failed on this input."))
        elif result.output.endswith(CUT_SUFFIX) or len(result.output.encode("utf-8")) > STORED_TEXT_LIMIT:
            _discard(discarded, item, "The reference solution printed too much output (over 10 KB).")
        else:
            rows.append({"input": item["input"], "expected": result.output, "reason": item["reason"]})
    return rows, discarded


def run_suggestions_job(request_id, retries_done=0, chat_fn=None, evaluate=None):
    """
    The body of the Celery task. Returns "done", "failed", "stale" or RETRY.
    runner.RunnerError is passed on (the task retries it like the reference check).
    """
    item = AITestCaseRequest.objects.select_related("problem").filter(
        pk=request_id, status=AITestCaseRequest.Status.PENDING
    ).first()
    if item is None:
        return "stale"
    problem = item.problem

    # Step 1: the AI's inputs (kept, so a sandbox retry does not ask the AI again).
    if not item.suggestions:
        public = [
            (case.input_data, case.expected_output)
            for case in problem.test_cases.filter(is_hidden=False).order_by("order", "id")
        ]
        messages = build_testcase_messages(problem.statement, problem.input_format, problem.output_format,
                                           problem.constraints, public)
        try:
            cases = suggest_inputs(messages, config=get_config(), chat_fn=chat_fn)
        except AIError as error:
            if error.retryable and retries_done < AI_MAX_RETRIES:
                return RETRY
            finish_failed(request_id, str(error))
            return "failed"
        except AIResponseError as error:
            logger.warning("AI test case request %s: invalid AI response (%s)", request_id, error)
            finish_failed(request_id, ERROR_INVALID)
            return "failed"
        except Exception:
            logger.exception("AI test case request %s failed", request_id)
            finish_failed(request_id, ERROR_INTERNAL)
            return "failed"
        item.suggestions = [{"input": case.input, "reason": case.reason} for case in cases]
        AITestCaseRequest.objects.filter(pk=item.pk).update(suggestions=item.suggestions)

    # Step 2: expected outputs from the reference solution, in the sandbox.
    reference = getattr(problem, "reference_solution", None)
    if reference is None:
        finish_failed(request_id, ERROR_NO_REFERENCE)
        return "failed"
    rows, discarded = compute_expected(problem, reference, item.suggestions, evaluate=evaluate)
    AITestCaseRequest.objects.filter(pk=item.pk, status=AITestCaseRequest.Status.PENDING).update(
        status=AITestCaseRequest.Status.DONE, suggestions=rows, discarded=discarded,
        error_message="" if item.suggestions else "The AI suggested no inputs.", finished_at=timezone.now(),
    )
    return "done"


def add_suggestions(item, selected, hidden, actor):
    """
    "Add selected": create a TestCase (weight 1) for each selected row.
    selected / hidden: sets of row numbers (0-based). Returns the new test cases.
    Raises AIHelperRefused. The caller clears the reference check result.
    """
    with transaction.atomic():
        item = AITestCaseRequest.objects.select_for_update(of=("self",)).select_related("problem").get(pk=item.pk)
        if item.status != AITestCaseRequest.Status.DONE:
            raise AIHelperRefused("These suggestions are not ready, or were already added.")
        rows = item.ready
        chosen = sorted(number for number in selected if 0 <= number < len(rows))
        if not chosen:
            raise AIHelperRefused('Tick "Add" for at least one suggested test case.')
        problem = item.problem
        first = next_test_case_order(problem)
        cases = [
            TestCase(
                problem=problem, input_data=rows[number]["input"], expected_output=rows[number]["expected"],
                is_hidden=number in hidden, weight=1, order=first + position,
            )
            for position, number in enumerate(chosen)
        ]
        TestCase.objects.bulk_create(cases)
        item.status = AITestCaseRequest.Status.ADDED
        item.added_count = len(cases)
        item.save(update_fields=["status", "added_count"])
        hidden_count = sum(1 for case in cases if case.is_hidden)
        # Counts only: no inputs or outputs in the audit log.
        record(actor, AuditLog.Action.AI_TEST_CASES_ADDED, problem, {
            "request_id": item.pk, "added": len(cases), "hidden": hidden_count, "public": len(cases) - hidden_count,
        })
    return cases

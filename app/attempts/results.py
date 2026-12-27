"""
What a student may see of their own submission. Used by BOTH the HTML page
and the JSON endpoint, so the privacy rule lives in one place.

SECURITY (see problems/models.py): for a hidden test case a student sees ONLY
its number, a "hidden" flag, the verdict and the time. Never the input, the
expected output, the program's output or stderr. A hidden row is built from
those four values only, so nothing else can slip through.

A test case counts as public only if it still exists, is public now, and was
public when it was judged. Everything else is treated as hidden.
"""
from django.urls import reverse

from judge.constants import Verdict

# Text sent in JSON is cut to this length (the page shows the first 200 characters).
JSON_TEXT_LIMIT = 10_000

SYSTEM_ERROR_MESSAGE = "System error, not your fault, please submit again."


def student_result_rows(submission):
    """One dict per result, in judging order. Hidden rows have no text fields at all."""
    rows = []
    number = 0
    for result in submission.results.select_related("test_case"):
        if result.is_custom_input:
            rows.append({
                "number": None,
                "custom": True,
                "hidden": False,
                "verdict": result.verdict,
                "time_ms": result.time_ms,
                "memory_kb": result.memory_kb,
                "input": submission.custom_input,  # The student's own input.
                "expected": None,
                "output": result.actual_output,
                "stderr": result.stderr,
            })
            continue

        number += 1
        case = result.test_case
        is_public = case is not None and not case.is_hidden and not result.is_hidden
        if not is_public:
            rows.append({
                "number": number,
                "custom": False,
                "hidden": True,
                "verdict": result.verdict,
                "time_ms": result.time_ms,
            })
            continue
        rows.append({
            "number": number,
            "custom": False,
            "hidden": False,
            "verdict": result.verdict,
            "time_ms": result.time_ms,
            "memory_kb": result.memory_kb,
            "input": case.input_data,
            "expected": case.expected_output,
            "output": result.actual_output,
            "stderr": result.stderr,
        })
    return rows


def _cut(text):
    """(text cut to JSON_TEXT_LIMIT, full length)."""
    text = text or ""
    return text[:JSON_TEXT_LIMIT], len(text)


def is_internal_error(submission):
    return submission.status == submission.Status.INTERNAL_ERROR or submission.verdict == Verdict.INTERNAL_ERROR


def submission_status_data(submission):
    """The JSON for the results panel. No score: marks are shown only after results are released."""
    results = []
    for row in student_result_rows(submission):
        item = {key: row[key] for key in ("number", "custom", "hidden", "verdict", "time_ms")}
        if not row["hidden"]:
            item["memory_kb"] = row["memory_kb"]  # Public and custom rows only, like the texts.
            for key in ("input", "expected", "output", "stderr"):
                if row[key] is None:
                    item[key] = None
                else:
                    item[key], item[key + "_length"] = _cut(row[key])
        results.append(item)

    compile_output, compile_length = _cut(submission.compile_output)
    internal_error = is_internal_error(submission)
    return {
        "id": submission.pk,
        "kind": submission.kind,
        "kind_display": "Run" if submission.kind == submission.Kind.RUN else "Submit",
        "auto_submitted": submission.auto_submitted,
        "language_display": submission.get_language_display(),
        "status": submission.status,
        "status_display": submission.get_status_display(),
        "done": submission.is_done,
        "verdict": submission.verdict,
        "verdict_display": submission.get_verdict_display() if submission.verdict else "",
        "internal_error": internal_error,
        "message": SYSTEM_ERROR_MESSAGE if internal_error else "",
        "passed": submission.passed_count,
        "total": submission.total_count,
        "max_time_ms": submission.max_time_ms,
        "time_limit_ms": submission.problem.time_limit_ms,
        "max_memory_kb": submission.max_memory_kb,
        "memory_limit_mb": submission.problem.memory_limit_mb,
        "compile_output": compile_output,
        "compile_output_length": compile_length,
        "results": results,
        "created_at": submission.created_at.isoformat(),
        "page_url": reverse("student_submission", args=[submission.pk]),
    }

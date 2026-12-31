"""Template helpers for judge results. Usage: {% load judge_ui %}"""
from django import template

from judge.formatting import format_memory
from judge.models import Submission
from judge.strip import build_cells, strip_context
from judge.student_words import verdict_words

register = template.Library()


@register.filter
def memory(kb):
    """{{ result.memory_kb|memory }} -> "512 KB", "12.3 MB", or "–" when not measured."""
    return format_memory(kb)


@register.inclusion_tag("judge/includes/student_verdict.html")
def student_verdict(verdict, status=None, problem=None, hint=False):
    """
    A verdict in words for STUDENT pages, with its short code small next to it:

        {% student_verdict submission.verdict status=submission.status problem=submission.problem hint=True %}

    hint=True adds one plain sentence under a failed result (judge/student_words.py).
    While there is no verdict yet, "queued"/"running" show "Waiting for the judge"/"Being judged".
    """
    if not verdict and status == "internal_error":
        verdict = "IE"
    info = verdict_words(
        verdict,
        getattr(problem, "time_limit_ms", None),
        getattr(problem, "memory_limit_mb", None),
    )
    return {
        "info": info,
        "unknown": verdict if verdict and info is None else "",
        "status": status or "",
        "show_hint": bool(hint and info and info["hint"]),
    }


@register.inclusion_tag("judge/includes/test_strip.html")
def result_strip(source, passed=None, total=None, size=""):
    """
    A row of small squares, one per test case, coloured by verdict, plus "X of Y".

        {% result_strip submission %}                         TestResults of a submission
        {% result_strip rows passed=... total=... %}          student rows (attempts/results.py)
        {% result_strip report.tests %}                      reference-check tests (passed = ACs)

    Cells hold only number, hidden flag and verdict, so this is safe on student pages.
    """
    if isinstance(source, Submission):
        items = source.results.all()  # Uses prefetch_related("results") when present.
        passed = source.passed_count if passed is None else passed
        total = source.total_count if total is None else total
    else:
        items = source or []
    cells = build_cells(items, total)
    shown, extra = strip_context(cells)
    if total is None:
        total = len(cells)
    if passed is None:
        passed = sum(1 for cell in cells if cell["tone"] == "ac")
    return {"cells": shown, "extra": extra, "passed": passed, "total": total, "size": size}

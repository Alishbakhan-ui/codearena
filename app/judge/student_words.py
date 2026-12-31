"""
Verdicts in plain words for STUDENT pages (UI polish task), with one hint each.
The ONE table: the template tag {% student_verdict %} (judge/templatetags/judge_ui.py)
and the solve page's results panel (static/js/student.js, through json_script)
both read it, so the words are the same everywhere.

Teacher pages keep the short codes (judge/includes/verdict_badge.html).
"""
from .constants import Verdict

# code -> (words, CSS class of the badge, hint shown under a failed result).
# {time_limit} and {memory_limit} are filled with the problem's limits.
STUDENT_VERDICTS = {
    Verdict.ACCEPTED: ("Accepted", "ca-v-ac", ""),
    Verdict.WRONG_ANSWER: (
        "Wrong answer", "ca-v-wa", "Your output was different from the expected output.",
    ),
    Verdict.RUNTIME_ERROR: (
        "Error while running", "ca-v-re",
        "Your program stopped with an error while it was running (for example a division by zero "
        "or reading past the end of a list).",
    ),
    Verdict.COMPILATION_ERROR: (
        "Compilation error", "ca-v-ce",
        "Your code could not be compiled. The compiler output shows the line with the mistake.",
    ),
    Verdict.TIME_LIMIT_EXCEEDED: (
        "Too slow (time limit)", "ca-v-limit", "Your program took longer than {time_limit}.",
    ),
    Verdict.MEMORY_LIMIT_EXCEEDED: (
        "Too much memory", "ca-v-limit", "Your program used more than {memory_limit} of memory.",
    ),
    Verdict.OUTPUT_LIMIT_EXCEEDED: (
        "Too much output", "ca-v-limit", "Your program printed more output than is allowed.",
    ),
    Verdict.INTERNAL_ERROR: (
        "System error (not your fault)", "ca-v-ie",
        "Something went wrong on our side. Please submit again: it does not count toward your limit.",
    ),
}


def seconds_text(milliseconds):
    """2000 -> "2 seconds", 1000 -> "1 second", 1500 -> "1.5 seconds"."""
    seconds = round((milliseconds or 0) / 1000, 2)
    number = f"{seconds:g}"
    return f"{number} second{'' if seconds == 1 else 's'}"


def verdict_words(verdict, time_limit_ms=None, memory_limit_mb=None):
    """{"code", "words", "css", "hint"} for a verdict code, or None for an empty/unknown code."""
    entry = STUDENT_VERDICTS.get(verdict)
    if entry is None:
        return None
    words, css, hint = entry
    hint = hint.format(
        time_limit=seconds_text(time_limit_ms) if time_limit_ms else "the time limit",
        memory_limit=f"{memory_limit_mb} MB" if memory_limit_mb else "the memory limit",
    )
    return {"code": str(verdict), "words": words, "css": css, "hint": hint}


def verdict_words_for_problem(problem):
    """{code: {...}} for every verdict, with this problem's limits in the hints (JSON for student.js)."""
    return {
        str(code): verdict_words(code, problem.time_limit_ms, problem.memory_limit_mb)
        for code in STUDENT_VERDICTS
    }

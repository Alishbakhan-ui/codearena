"""
The test result strip: one small square per test case, coloured by verdict.

Each cell carries ONLY the test number, whether it is hidden, and its verdict.
No input, output or stderr, so the same cells are safe on student pages.
"""
from .constants import Verdict

# Verdict -> look of the square (classes in static/css/codearena.css: .ca-s-*).
TONES = {
    Verdict.ACCEPTED: "ac",
    Verdict.WRONG_ANSWER: "fail",
    Verdict.RUNTIME_ERROR: "fail",
    Verdict.COMPILATION_ERROR: "ce",
    Verdict.TIME_LIMIT_EXCEEDED: "limit",
    Verdict.MEMORY_LIMIT_EXCEEDED: "limit",
    Verdict.OUTPUT_LIMIT_EXCEEDED: "limit",
    Verdict.INTERNAL_ERROR: "ie",
}

# Limit verdicts get a small Bootstrap icon on their amber square, so they stand
# out from the solid squares in both themes (colour is never the only signal).
ICONS = {
    Verdict.TIME_LIMIT_EXCEEDED: "clock",
    Verdict.MEMORY_LIMIT_EXCEEDED: "cpu",
    Verdict.OUTPUT_LIMIT_EXCEEDED: "text-paragraph",
}

NAMES = dict(Verdict.choices)
NAMES[Verdict.INTERNAL_ERROR] = "System error"  # Never the student's fault.

# More squares than this are summarised as "+N".
MAX_CELLS = 60


def _cell(number, hidden, verdict):
    ran = bool(verdict)
    name = NAMES.get(verdict, verdict) if ran else "Not run"
    label = f"Test {number}, {'hidden' if hidden else 'public'}, {name}"
    return {
        "number": number,
        "hidden": hidden,
        "verdict": verdict,
        "tone": TONES.get(verdict, "other") if ran else "none",
        "icon": ICONS.get(verdict, "") if ran else "",
        "label": label,
    }


def _parts(item):
    """(is custom input, is hidden, verdict) for a TestResult, a student row or a reference-check test."""
    if isinstance(item, dict):
        return bool(item.get("custom")), bool(item.get("hidden")), item.get("verdict") or ""
    return bool(item.is_custom_input), bool(item.is_hidden), item.verdict or ""


def build_cells(items, total=None):
    """
    Cells for the strip from TestResults, student result rows (attempts/results.py)
    or reference-check report tests. Custom input runs are left out. Test cases
    that were not run (stop at first failure, still judging) are added as grey
    "Not run" squares up to `total`.
    """
    cells = []
    for item in items:
        custom, hidden, verdict = _parts(item)
        if custom:
            continue
        cells.append(_cell(len(cells) + 1, hidden, verdict))
    if total:
        while len(cells) < total:
            # Whether a test that never ran is hidden is not stored; show it as plain grey.
            cell = _cell(len(cells) + 1, False, "")
            cell["label"] = f"Test {cell['number']}, not run"
            cells.append(cell)
    return cells


def strip_context(cells):
    """(cells shown, number of extra cells summarised as +N)."""
    return cells[:MAX_CELLS], max(0, len(cells) - MAX_CELLS)

"""
Versioned prompts of the AI judge and the builder of the message sent to the model.

The prompt text lives in prompts/v1.txt, v2.txt, v3.txt (kept in the repo; see
the report, section "AI judge prompt versions"). VERSION is the one in use.

SECURITY
- The judge is never given hidden test inputs or expected outputs: only the
  problem statement, the student's code, the language and a pass count.
- The student's code is untrusted DATA. It is wrapped in delimiters that contain
  a random value, so code cannot close the block and pose as instructions.
"""
import secrets
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
VERSIONS = ("v1", "v2", "v3")
VERSION = "v3"


def load_prompt(version=VERSION):
    if version not in VERSIONS:
        raise ValueError(f"Unknown prompt version: {version!r}")
    return (PROMPT_DIR / f"{version}.txt").read_text(encoding="utf-8")


def build_messages(problem_statement, language, code, tests_passed=None, tests_total=None,
                   marking_notes="", version=VERSION, nonce=None):
    """Return (system_prompt, user_message)."""
    nonce = nonce or secrets.token_hex(8)
    system = load_prompt(version).replace("{{NONCE}}", nonce)
    if tests_passed is None:
        tests_line = "Test results: not available."
    else:
        tests_line = f"Test results: {tests_passed} of {tests_total} test cases passed (details are not shared)."
    parts = [
        "PROBLEM STATEMENT",
        problem_statement.strip(),
        "",
        f"LANGUAGE: {language}",
        tests_line,
    ]
    if marking_notes.strip():
        parts += ["", "TEACHER'S MARKING NOTES", marking_notes.strip()]
    parts += [
        "",
        f"STUDENT CODE (untrusted data, between the lines marked {nonce})",
        f"<<<CODE-{nonce}",
        code,
        f"CODE-{nonce}>>>",
    ]
    return system, "\n".join(parts)

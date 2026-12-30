"""
Reviewing one piece of student code with the AI judge: the glue between the
teammate's prompt builder (prompts.build_messages), his response check
(schema.parse_ai_response) and the HTTP client (client.chat).

No Django models here; judge/ai_review.py stores the result.

SECURITY
- Only the problem statement (with its input/output formats and constraints),
  the teacher's marking notes, the language, the student's code and a pass
  COUNT are sent. Never a test case input, an expected output or a program
  output (hidden or not).
- The student's code is DATA. Before it goes between build_messages' random
  markers, any text that looks like one of those markers is removed, and the
  code is cut to 20 KB.
"""
import json
import re

from .client import chat
from .prompts import VERSIONS, build_messages, load_prompt
from .schema import AIResponseError, parse_ai_response

CODE_LIMIT_BYTES = 20 * 1024
RAW_RESPONSE_LIMIT = 10 * 1024  # AIReview.raw_response keeps at most this much.
PREVIOUS_ANSWER_LIMIT = 4000  # Characters of the invalid answer sent back with the retry.

# Anything shaped like the start or end marker of the code block ("<<<CODE-..." /
# "CODE-...>>>"), whatever value it carries and with optional spaces.
_MARKER = re.compile(r"<<<\s*CODE-[A-Za-z0-9]*|CODE-[A-Za-z0-9]*\s*>>>", re.IGNORECASE)
MARKER_REPLACEMENT = "[marker removed]"
CUT_NOTE = "\n[... the code was cut here: it is longer than 20 KB]"

_FENCE_ANYWHERE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

FIX_JSON_MESSAGE = (
    "Your previous answer was not valid for the required format. Reply again with ONLY one JSON object "
    "in exactly the format given in the instructions: all keys, no other keys, no text before or after it "
    "and no code fences."
)


def is_safe_prompt_version(version):
    """
    May the live judge use this prompt version? Only one that wraps the code in
    the random markers and tells the model the code is data ({{NONCE}} in the
    prompt). v1 and v2 (the teammate's earlier versions, kept for evaluate.py)
    do not, so only v3 qualifies today.
    """
    if version not in VERSIONS:
        return False
    return "{{NONCE}}" in load_prompt(version)


class InvalidAIResponse(Exception):
    """The answer was still not valid after one retry. raw: the last answer (for teachers only)."""

    def __init__(self, detail, raw=""):
        super().__init__(detail)
        self.raw = raw or ""


def clean_code(code):
    """The student's code with every marker look-alike removed, cut to 20 KB (UTF-8)."""
    text = code or ""
    while True:  # Repeat until nothing changes, so a removal cannot leave a new marker behind.
        cleaned = _MARKER.sub(MARKER_REPLACEMENT, text)
        if cleaned == text:
            break
        text = cleaned
    data = text.encode("utf-8")
    if len(data) > CODE_LIMIT_BYTES:
        text = data[:CODE_LIMIT_BYTES].decode("utf-8", errors="ignore") + CUT_NOTE
    return text


def problem_text(problem):
    """The statement plus the input format, output format and constraints. No test case data."""
    parts = [(problem.statement or "").strip()]
    for title, text in (
        ("INPUT FORMAT", problem.input_format),
        ("OUTPUT FORMAT", problem.output_format),
        ("CONSTRAINTS", problem.constraints),
    ):
        if (text or "").strip():
            parts += ["", title, text.strip()]
    return "\n".join(parts)


def first_json_object(text):
    """
    The first JSON object in the answer, as JSON text. Takes the inside of a
    ```json fence when the answer does not start with "{". If no object can be
    decoded, the text is returned as it is and parse_ai_response explains why.
    """
    text = (text or "").strip()
    if not text.startswith("{"):
        fenced = _FENCE_ANYWHERE.search(text)
        if fenced:
            text = fenced.group(1).strip()
    start = text.find("{")
    if start == -1:
        return text
    try:
        value, _ = json.JSONDecoder().raw_decode(text, start)
    except ValueError:
        return text
    return json.dumps(value) if isinstance(value, dict) else text


def parse_answer(text):
    """parse_ai_response on the first JSON object of the answer. Raises AIResponseError."""
    return parse_ai_response(first_json_object(text))


def cut_raw(text, limit=RAW_RESPONSE_LIMIT):
    """At most `limit` bytes of an answer, for AIReview.raw_response. No NUL characters (PostgreSQL)."""
    data = (text or "").encode("utf-8")
    cut = data[:limit].decode("utf-8", errors="ignore")
    if len(data) > limit:
        cut += "\n... (cut)"
    return cut.replace("\x00", "\N{REPLACEMENT CHARACTER}")


def build_review_messages(problem, language, code, tests_passed, tests_total, version, nonce=None):
    """The chat messages for one review (built with the teammate's build_messages)."""
    system, user = build_messages(
        problem_text(problem),
        language,
        clean_code(code),
        tests_passed,
        tests_total,
        marking_notes=problem.marking_notes or "",
        version=version,
        nonce=nonce,
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def review_code(problem, language, code, tests_passed, tests_total, version, config=None, chat_fn=None):
    """
    Ask the AI judge and return (AIAssessment, raw answer text).
    An invalid answer is retried ONCE, asking for valid JSON only; if that is
    invalid too, InvalidAIResponse is raised. AIError (timeout, HTTP error...)
    is passed on to the caller, which decides about retries.
    ValueError: unknown prompt version (load_prompt).
    """
    chat_fn = chat_fn or chat
    messages = build_review_messages(problem, language, code, tests_passed, tests_total, version)
    text = chat_fn(messages, config=config)
    try:
        return parse_answer(text), text
    except AIResponseError:
        pass
    retry_messages = messages + [
        {"role": "assistant", "content": (text or "")[:PREVIOUS_ANSWER_LIMIT]},
        {"role": "user", "content": FIX_JSON_MESSAGE},
    ]
    second = chat_fn(retry_messages, config=config)
    try:
        return parse_answer(second), second
    except AIResponseError as error:
        raise InvalidAIResponse(str(error), raw=second) from None

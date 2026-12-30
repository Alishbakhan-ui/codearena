"""
The AI test case helper (Task 6, item 7): the prompt, the strict check of the
AI's answer and the call. The AI suggests INPUTS only; the expected outputs
are computed by running the problem's reference solution in the sandbox
(judge/ai_testcases.py). The AI never provides an expected output.

SECURITY: only the statement, the input/output formats, the constraints and
the PUBLIC examples are sent. Hidden test cases never reach this module: the
caller passes the public ones only, and build_testcase_messages takes plain
(input, output) pairs, not TestCase objects.

The prompt is prompts/testcases_v1.txt. It is not one of the judge's prompt
versions (prompts.VERSIONS), so it is read here, from the same folder.
"""
import json

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .client import chat
from .prompts import PROMPT_DIR
from .review import first_json_object
from .schema import AIResponseError

PROMPT_VERSION = "testcases_v1"
MAX_CASES = 10
MAX_INPUT_CHARS = 10_000
MAX_REASON_CHARS = 300
MAX_EXAMPLES = 5
EXAMPLE_TEXT_LIMIT = 2000
TEXT_LIMIT = 8000  # Statement, formats and constraints are each cut to this many characters.

FIX_JSON_MESSAGE = (
    'Your previous answer was not valid. Reply again with ONLY one JSON object of the form '
    '{"cases": [{"input": "...", "reason": "..."}]} with at most 10 cases, no other keys, '
    "no text before or after it and no code fences."
)


class SuggestedCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: str  # Too-long inputs are discarded later with a reason, not rejected here.
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def reason_is_one_short_line(cls, reason):
        line = " ".join(reason.split())
        return line[:MAX_REASON_CHARS]


class SuggestedCases(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cases: list[SuggestedCase]

    @field_validator("cases", mode="before")
    @classmethod
    def at_most_ten(cls, cases):
        return cases[:MAX_CASES] if isinstance(cases, list) else cases


def load_testcase_prompt():
    return (PROMPT_DIR / f"{PROMPT_VERSION}.txt").read_text(encoding="utf-8")


def _cut(text, limit):
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "\n... (cut)"


def build_testcase_messages(statement, input_format, output_format, constraints, public_examples):
    """
    public_examples: [(input, expected output), ...] of PUBLIC test cases only.
    Returns the chat messages.
    """
    parts = ["PROBLEM STATEMENT", _cut(statement, TEXT_LIMIT)]
    for title, text in (("INPUT FORMAT", input_format), ("OUTPUT FORMAT", output_format),
                        ("CONSTRAINTS", constraints)):
        if (text or "").strip():
            parts += ["", title, _cut(text, TEXT_LIMIT)]
    examples = list(public_examples)[:MAX_EXAMPLES]
    if examples:
        parts += ["", "PUBLIC EXAMPLES (students can see these)"]
        for number, (example_input, example_output) in enumerate(examples, 1):
            parts += [f"Example {number} input:", _cut(example_input, EXAMPLE_TEXT_LIMIT),
                      f"Example {number} output:", _cut(example_output, EXAMPLE_TEXT_LIMIT)]
    return [
        {"role": "system", "content": load_testcase_prompt()},
        {"role": "user", "content": "\n".join(parts)},
    ]


def parse_testcase_response(text):
    """A validated SuggestedCases, or AIResponseError."""
    candidate = first_json_object(text)
    try:
        data = json.loads(candidate)
    except (TypeError, ValueError) as error:
        raise AIResponseError(f"Broken JSON: {error}") from None
    if not isinstance(data, dict):
        raise AIResponseError("The JSON is not an object.")
    try:
        return SuggestedCases.model_validate(data)
    except ValidationError as error:
        raise AIResponseError(f"Invalid fields: {error.error_count()} problem(s)") from None


def suggest_inputs(messages, config=None, chat_fn=None):
    """
    Ask the AI; one retry if the answer is invalid. Returns a list of
    SuggestedCase. Raises AIError (network/HTTP) or AIResponseError (still invalid).
    """
    chat_fn = chat_fn or chat
    text = chat_fn(messages, config=config)
    try:
        return parse_testcase_response(text).cases
    except AIResponseError:
        pass
    retry = messages + [
        {"role": "assistant", "content": (text or "")[:4000]},
        {"role": "user", "content": FIX_JSON_MESSAGE},
    ]
    return parse_testcase_response(chat_fn(retry, config=config)).cases

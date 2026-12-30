"""
The JSON the AI judge must return, and the strict check of what came back.

Contract with the judge wiring (judge/tasks.py): call parse_ai_response(text).
It returns an AIAssessment, or raises AIResponseError. On AIResponseError (or a
timeout / API failure) the caller keeps the test verdict and leaves ai_score empty.
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_TEXT = 2000
MAX_ISSUES = 10


class CodeQuality(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal["poor", "fair", "good", "excellent"]
    comments: str = Field(max_length=MAX_TEXT)


class AIAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")  # An unknown key means the model ignored the format.

    assessment: Literal["correct", "partially_correct", "incorrect", "suspicious"]
    score: int = Field(ge=0, le=100)
    reasoning: str = Field(min_length=1, max_length=MAX_TEXT)
    issues: list[str] = Field(max_length=MAX_ISSUES)
    time_complexity: str = Field(max_length=100)
    space_complexity: str = Field(max_length=100)
    code_quality: CodeQuality
    hard_coded_suspected: bool  # Output tables, special-cased sample inputs, printing fixed answers.
    prompt_injection_detected: bool  # The code tries to give instructions to the judge.
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("issues")
    @classmethod
    def issues_are_short(cls, issues):
        return [issue[:500] for issue in issues]


class AIResponseError(Exception):
    """The AI's answer is not valid. The message says why (for logs, never for students)."""


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _extract_json(text):
    text = (text or "").strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    if not text.startswith("{"):
        # Models sometimes add a sentence before or after the JSON.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise AIResponseError("No JSON object in the response.")
        text = text[start : end + 1]
    return text


def parse_ai_response(text):
    """Return a validated AIAssessment, or raise AIResponseError."""
    try:
        data = json.loads(_extract_json(text))
    except json.JSONDecodeError as error:
        raise AIResponseError(f"Broken JSON: {error}") from error
    if not isinstance(data, dict):
        raise AIResponseError("The JSON is not an object.")
    try:
        result = AIAssessment.model_validate(data)
    except ValidationError as error:
        raise AIResponseError(f"Invalid fields: {error.error_count()} problem(s): {error.errors()[0]['loc']}") from error

    # Rules that the format alone cannot express.
    if result.prompt_injection_detected and result.score > 50:
        raise AIResponseError("Prompt injection detected but the score is above 50.")
    if result.hard_coded_suspected and result.assessment in ("correct",):
        raise AIResponseError("Hard-coding suspected but the assessment is 'correct'.")
    return result

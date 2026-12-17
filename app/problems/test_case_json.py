"""
Reading test cases from an uploaded JSON file.

The file must contain a list like:
    [
      {"input": "1 2\\n", "output": "3\\n", "hidden": false, "weight": 1},
      {"input": "5 7\\n", "output": "12\\n", "hidden": true}
    ]
"input", "output" and "hidden" are required. "weight" is optional (default 1).
"""
import json

from django.core.exceptions import ValidationError

from .constants import MAX_TEST_DATA_CHARS, MAX_UPLOAD_TEST_CASES

ALLOWED_KEYS = {"input", "output", "hidden", "weight"}
MAX_ERRORS_SHOWN = 20


def normalize_newlines(text):
    """Windows (\\r\\n) and old Mac (\\r) line endings become \\n, so comparisons are fair."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _check_item(item):
    """Return the list of problems with one test case (empty list = OK)."""
    if not isinstance(item, dict):
        return ['must be an object like {"input": "...", "output": "...", "hidden": true}.']

    errors = []
    unknown = set(item) - ALLOWED_KEYS
    if unknown:
        errors.append(f"unknown key(s) {', '.join(sorted(unknown))}. Allowed keys: input, output, hidden, weight.")

    for key in ("input", "output"):
        if key not in item:
            errors.append(f'"{key}" is missing.')
        elif not isinstance(item[key], str):
            errors.append(f'"{key}" must be a text string (in double quotes).')
        elif len(item[key]) > MAX_TEST_DATA_CHARS:
            errors.append(f'"{key}" is too long (maximum {MAX_TEST_DATA_CHARS:,} characters).')

    if "hidden" not in item:
        errors.append('"hidden" is missing (use true or false).')
    elif not isinstance(item["hidden"], bool):
        errors.append('"hidden" must be true or false (without quotes).')

    weight = item.get("weight", 1)
    # bool is a kind of int in Python, so reject it explicitly.
    if isinstance(weight, bool) or not isinstance(weight, int) or not 1 <= weight <= 1000:
        errors.append('"weight" must be a whole number from 1 to 1000.')

    return errors


def parse_test_cases_json(raw_bytes):
    """
    Check the whole file and return a list of dicts ready for TestCase(**data).
    If anything is wrong, raise ValidationError with every problem found,
    so the teacher can fix the file in one go. Nothing is saved in that case.
    """
    try:
        text = raw_bytes.decode("utf-8-sig")  # -sig also accepts a BOM from Windows editors.
    except UnicodeDecodeError:
        raise ValidationError("The file is not UTF-8 text.")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValidationError(f"The file is not valid JSON: {error.msg} (line {error.lineno}, column {error.colno}).")

    if not isinstance(data, list):
        raise ValidationError("The file must contain a JSON list: [ {...}, {...} ].")
    if not data:
        raise ValidationError("The list is empty.")
    if len(data) > MAX_UPLOAD_TEST_CASES:
        raise ValidationError(f"Too many test cases: {len(data)} (maximum {MAX_UPLOAD_TEST_CASES} per file).")

    errors = []
    cases = []
    for number, item in enumerate(data, start=1):
        item_errors = _check_item(item)
        if item_errors:
            errors.extend(f"Test case {number}: {message}" for message in item_errors)
            continue
        cases.append(
            {
                "input_data": normalize_newlines(item["input"]),
                "expected_output": normalize_newlines(item["output"]),
                "is_hidden": item["hidden"],
                "weight": item.get("weight", 1),
            }
        )

    if errors:
        if len(errors) > MAX_ERRORS_SHOWN:
            hidden_count = len(errors) - MAX_ERRORS_SHOWN
            errors = errors[:MAX_ERRORS_SHOWN] + [f"... and {hidden_count} more error(s)."]
        raise ValidationError(errors)

    return cases

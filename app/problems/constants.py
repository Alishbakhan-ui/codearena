"""Constants shared by problems, tests and (later) the code runner and judge."""
from django.db import models


class Language(models.TextChoices):
    # C and C++ share one small compiler image (runners/gcc), which suits a low-RAM laptop.
    PYTHON = "python", "Python 3"
    C = "c", "C"
    CPP = "cpp", "C++"


class ComparisonMode(models.TextChoices):
    """How a program's output is compared with the expected output."""

    EXACT = "exact", "Exact match"
    IGNORE_TRAILING_WHITESPACE = "ignore_trailing_whitespace", "Ignore trailing whitespace"
    TOKEN = "token", "Token by token"
    FLOAT_TOLERANCE = "float_tolerance", "Numbers with a tolerance"


class Difficulty(models.TextChoices):
    EASY = "easy", "Easy"
    MEDIUM = "medium", "Medium"
    HARD = "hard", "Hard"


# The (value, display name) lists, e.g. LANGUAGES = [("python", "Python 3"), ...]
LANGUAGES = Language.choices
COMPARISON_MODES = ComparisonMode.choices
DIFFICULTY = Difficulty.choices


def default_allowed_languages():
    """Default for Exam.allowed_languages: every language."""
    return list(Language.values)


# A problem can only be published with at least this many test cases.
MIN_PUBLIC_TEST_CASES = 2
MIN_HIDDEN_TEST_CASES = 8

# Size limits, so one form or upload cannot fill the database.
MAX_TEST_DATA_CHARS = 200_000  # Per test case input or expected output.
MAX_CODE_CHARS = 100_000  # Per starter code or reference solution.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB JSON file.
MAX_UPLOAD_TEST_CASES = 200  # Test cases in one JSON file.

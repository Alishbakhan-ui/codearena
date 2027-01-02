"""
Problems, their test cases, and Exams (shown in the UI as "Tests").

SECURITY: hidden test cases (TestCase.is_hidden=True) must NEVER be sent to
students: not in a page, not in an API response, not in an error message,
not in the judge's feedback. Only teacher/admin pages may show them.
Students may only ever see public test cases (is_hidden=False).
"""
import secrets
import string

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from .constants import (
    MIN_HIDDEN_TEST_CASES,
    MIN_PUBLIC_TEST_CASES,
    ComparisonMode,
    Difficulty,
    Language,
    default_allowed_languages,
)


def user_can_edit(obj, user):
    """Admins can edit everything. Teachers can edit only what they created."""
    return user.role == "admin" or obj.created_by_id == user.pk


class Problem(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    class ReferenceCheckStatus(models.TextChoices):
        NOT_CHECKED = "not_checked", "Not checked"
        PASSED = "passed", "Passed"
        FAILED = "failed", "Failed"

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    statement = models.TextField()  # Markdown.
    input_format = models.TextField(blank=True)
    output_format = models.TextField(blank=True)
    constraints = models.TextField(blank=True)
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices, default=Difficulty.EASY)
    tags = models.CharField(max_length=255, blank=True)  # Comma-separated.

    # Limits and judging
    time_limit_ms = models.PositiveIntegerField(
        default=2000, validators=[MinValueValidator(100), MaxValueValidator(10000)]
    )
    memory_limit_mb = models.PositiveIntegerField(
        default=256, validators=[MinValueValidator(32), MaxValueValidator(1024)]
    )
    comparison_mode = models.CharField(
        max_length=30, choices=ComparisonMode.choices, default=ComparisonMode.IGNORE_TRAILING_WHITESPACE
    )
    float_tolerance = models.FloatField(
        default=1e-6, validators=[MinValueValidator(0.0), MaxValueValidator(1.0)]
    )
    stop_on_first_fail = models.BooleanField(default=False)

    # Scoring
    marks = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1), MaxValueValidator(1000)])
    public_tests_count = models.BooleanField(default=True)  # Do public test cases count toward the score?
    test_weight_percent = models.PositiveSmallIntegerField(default=80, validators=[MaxValueValidator(100)])
    ai_weight_percent = models.PositiveSmallIntegerField(default=20, validators=[MaxValueValidator(100)])
    marking_notes = models.TextField(blank=True)  # Instructions for the AI judge.

    # Workflow
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    reference_check_status = models.CharField(
        max_length=20, choices=ReferenceCheckStatus.choices, default=ReferenceCheckStatus.NOT_CHECKED
    )
    reference_check_report = models.JSONField(default=dict, blank=True)
    reference_checked_at = models.DateTimeField(null=True, blank=True)

    # If the creator is deleted, the problem stays (and only admins can edit it).
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="problems_created",
        limit_choices_to={"role__in": ["teacher", "admin"]},
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        if (
            self.test_weight_percent is not None
            and self.ai_weight_percent is not None
            and self.test_weight_percent + self.ai_weight_percent != 100
        ):
            raise ValidationError({"ai_weight_percent": "Test weight and AI weight must add up to 100."})

    def can_edit(self, user):
        return user_can_edit(self, user)

    @property
    def tag_list(self):
        return [tag.strip() for tag in self.tags.split(",") if tag.strip()]

    def count_test_cases(self):
        """Return (number of public test cases, number of hidden test cases)."""
        public = self.test_cases.filter(is_hidden=False).count()
        hidden = self.test_cases.filter(is_hidden=True).count()
        return public, hidden

    def publish_blockers(self):
        """The reasons this problem cannot be published yet (empty list = OK)."""
        reasons = []
        public, hidden = self.count_test_cases()
        if public < MIN_PUBLIC_TEST_CASES:
            reasons.append(f"It needs at least {MIN_PUBLIC_TEST_CASES} public test cases (it has {public}).")
        if hidden < MIN_HIDDEN_TEST_CASES:
            reasons.append(f"It needs at least {MIN_HIDDEN_TEST_CASES} hidden test cases (it has {hidden}).")
        if not hasattr(self, "reference_solution"):
            reasons.append("It needs a reference solution.")
        if self.reference_check_status != self.ReferenceCheckStatus.PASSED:
            reasons.append("The reference check must have passed.")
        return reasons


class StarterCode(models.Model):
    """Code a student starts with, one per language."""

    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name="starter_codes")
    language = models.CharField(max_length=10, choices=Language.choices)
    code = models.TextField()

    class Meta:
        ordering = ["language"]
        constraints = [
            models.UniqueConstraint(fields=["problem", "language"], name="unique_starter_code_per_language"),
        ]

    def __str__(self):
        return f"{self.problem} – {self.get_language_display()}"


class ReferenceSolution(models.Model):
    """The teacher's correct solution, used to check the test cases."""

    problem = models.OneToOneField(Problem, on_delete=models.CASCADE, related_name="reference_solution")
    language = models.CharField(max_length=10, choices=Language.choices)
    code = models.TextField()

    def __str__(self):
        return f"Reference solution for {self.problem}"


class TestCase(models.Model):
    """One input and its expected output. See the SECURITY note at the top of this file."""

    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name="test_cases")
    input_data = models.TextField(blank=True)
    expected_output = models.TextField(blank=True)
    # Hidden by default, so a test case is never shown to students by accident.
    is_hidden = models.BooleanField(default=True)
    weight = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(1000)])
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        kind = "hidden" if self.is_hidden else "public"
        return f"{self.problem} – test {self.order} ({kind})"


# Test opening/closing times must fall in these years (4-digit years only; the
# browser's date picker can otherwise accept years like 232222).
EXAM_MIN_YEAR = 2020
EXAM_MAX_YEAR = 2100


def _year_of(moment):
    """The year in Pakistan time (aware datetimes), else the year as stored."""
    if timezone.is_aware(moment):
        return timezone.localtime(moment).year
    return moment.year


def _minutes_text(minutes):
    minutes = int(minutes)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def generate_access_code():
    """A new random 8-character code (letters and digits) that no Exam uses yet."""
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        if not Exam.objects.filter(access_code=code).exists():
            return code


class Exam(models.Model):
    """A timed set of problems. Shown in the UI as a "Test"."""

    class ScoringMode(models.TextChoices):
        PARTIAL = "partial", "Partial marks"
        ALL_OR_NOTHING = "all_or_nothing", "All or nothing"

    class CountedSubmission(models.TextChoices):
        BEST = "best", "Best submission"
        LAST = "last", "Last submission"

    class DuringTestFeedback(models.TextChoices):
        """What a student sees of a Submit while the test runs (enforced in attempts/results.py)."""
        FULL = "full", "Full results"
        VERDICT = "verdict", "Verdict only"
        SUBMITTED = "submitted", 'Only "Submitted"'

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    problems = models.ManyToManyField(Problem, through="ExamProblem", related_name="exams")
    opens_at = models.DateTimeField()
    closes_at = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField(
        default=60, validators=[MinValueValidator(1), MaxValueValidator(1440)]
    )
    allowed_languages = models.JSONField(default=default_allowed_languages)
    max_submissions_per_problem = models.PositiveIntegerField(
        default=10, validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    scoring_mode = models.CharField(max_length=20, choices=ScoringMode.choices, default=ScoringMode.PARTIAL)
    counted_submission = models.CharField(
        max_length=10, choices=CountedSubmission.choices, default=CountedSubmission.BEST
    )
    wrong_attempt_penalty = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    # Until results are released (and the student's attempt is over), a student
    # sees this much of each Submit: everything, only the verdict and "passed X
    # of Y", or only "Submitted". Teachers always see everything. Run results
    # (examples and custom input only) are not affected.
    during_test_feedback = models.CharField(
        "During the test, students see",
        max_length=10,
        choices=DuringTestFeedback.choices,
        default=DuringTestFeedback.VERDICT,  # New tests: verdict only (safer). Saved tests keep their value.
    )
    # Set automatically in save(); see generate_access_code().
    access_code = models.CharField(max_length=8, unique=True, editable=False)
    # Optional. Stored hashed (never as plain text); empty means no password.
    password = models.CharField(max_length=128, blank=True)
    assigned_students = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="assigned_exams",
        blank=True,
        limit_choices_to={"role": "student"},
    )
    # Students can join (with the access code) only a published test.
    is_published = models.BooleanField(default=False)
    results_released = models.BooleanField(default=False)
    # Only while results are released: students see a standings table (rank, name, total).
    show_standings = models.BooleanField(default=False)
    # The AI judge's reasoning and issues are shown to students only when this
    # is on AND results are released (attempts/results.py student_ai_feedback).
    show_ai_feedback = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exams_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-opens_at"]
        verbose_name = "test"
        verbose_name_plural = "tests"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.access_code:
            self.access_code = generate_access_code()
        super().save(*args, **kwargs)

    def clean(self):
        errors = {}
        for name, label in (("opens_at", "opening"), ("closes_at", "closing")):
            moment = getattr(self, name)
            if moment and not EXAM_MIN_YEAR <= _year_of(moment) <= EXAM_MAX_YEAR:
                errors[name] = (
                    f"The {label} year must be between {EXAM_MIN_YEAR} and {EXAM_MAX_YEAR} (a 4-digit year)."
                )
        if self.opens_at and self.closes_at and not errors:
            window_seconds = (self.closes_at - self.opens_at).total_seconds()
            if self.closes_at <= self.opens_at:
                errors["closes_at"] = "The closing time must be after the opening time."
            elif self.duration_minutes and self.duration_minutes * 60 > window_seconds:
                errors["duration_minutes"] = (
                    f"The duration ({_minutes_text(self.duration_minutes)}) is longer than the time between "
                    f"opening and closing ({_minutes_text(window_seconds // 60)}). "
                    "Make the duration shorter or the test window longer."
                )

        languages = self.allowed_languages
        if not isinstance(languages, list) or not languages:
            errors["allowed_languages"] = "Choose at least one language."
        elif any(language not in Language.values for language in languages):
            errors["allowed_languages"] = "Unknown language. Allowed: " + ", ".join(Language.values) + "."

        if errors:
            raise ValidationError(errors)

    def can_edit(self, user):
        return user_can_edit(self, user)

    def regenerate_access_code(self):
        self.access_code = generate_access_code()
        self.save(update_fields=["access_code"])

    # Exam passwords are hashed exactly like user passwords.
    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return bool(self.password) and check_password(raw_password, self.password)

    @property
    def has_password(self):
        return bool(self.password)

    @property
    def time_status(self):
        """ "Upcoming", "Open" or "Closed", compared with the current time."""
        now = timezone.now()
        if now < self.opens_at:
            return "Upcoming"
        if now < self.closes_at:
            return "Open"
        return "Closed"

    def get_allowed_languages_display(self):
        names = dict(Language.choices)
        return [names.get(code, code) for code in self.allowed_languages]


class ExamProblem(models.Model):
    """A problem inside an Exam, with its position."""

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="exam_problems")
    # PROTECT: a problem that is used in a test cannot be deleted.
    problem = models.ForeignKey(Problem, on_delete=models.PROTECT, related_name="exam_entries")
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["exam", "problem"], name="unique_problem_per_exam"),
        ]

    def __str__(self):
        return f"{self.exam} – {self.order}. {self.problem}"

    def clean(self):
        # Only published problems can be added. (A problem already in a test
        # that is archived later stays in that test.)
        if self._state.adding and self.problem_id and self.problem.status != Problem.Status.PUBLISHED:
            raise ValidationError({"problem": "Only published problems can be added to a test."})

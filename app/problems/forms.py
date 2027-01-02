from django import forms
from django.db.models import Q
from django.utils.text import slugify

from accounts.forms import BootstrapFormMixin
from accounts.models import User
from core.platform import enabled_language_choices, enabled_languages

from .constants import LANGUAGES, MAX_CODE_CHARS, MAX_TEST_DATA_CHARS, MAX_UPLOAD_BYTES, Language
from .models import EXAM_MAX_YEAR, EXAM_MIN_YEAR, Exam, ExamProblem, Problem, ReferenceSolution, TestCase
from .test_case_json import normalize_newlines, parse_test_cases_json

MONOSPACE = {"class": "font-monospace", "spellcheck": "false"}

# The browser's date-time picker accepts only these (4-digit years); Exam.clean checks the same on the server.
DATETIME_RANGE = {"min": f"{EXAM_MIN_YEAR}-01-01T00:00", "max": f"{EXAM_MAX_YEAR}-12-31T23:59"}
DATETIME_INVALID = (
    f"Enter a date and time with a 4-digit year between {EXAM_MIN_YEAR} and {EXAM_MAX_YEAR}, "
    "for example 30 Dec 2026, 11:30 PM."
)


# --- Problems -------------------------------------------------------------------

class ProblemForm(BootstrapFormMixin, forms.ModelForm):
    """
    All the fields a teacher edits. status, the reference check fields and
    created_by are not here: they change only through the Publish / Archive /
    Run reference check buttons, so their rules cannot be skipped.
    """

    # The groups of fields always shown on the page, in order.
    FIELD_GROUPS = [
        ("Basics", ["title", "difficulty", "tags"]),
        ("Statement", ["statement", "input_format", "output_format", "constraints"]),
    ]
    # Folded into "Advanced settings" (defaults are fine for most problems). The
    # section opens by itself when one of these fields has an error.
    ADVANCED_GROUPS = [
        ("Web address", ["slug"]),
        ("Limits and judging", ["time_limit_ms", "memory_limit_mb", "comparison_mode", "float_tolerance",
                                "stop_on_first_fail"]),
        ("Scoring", ["marks", "public_tests_count", "test_weight_percent", "ai_weight_percent", "marking_notes"]),
    ]

    class Meta:
        model = Problem
        fields = [
            "title", "slug", "difficulty", "tags",
            "statement", "input_format", "output_format", "constraints",
            "time_limit_ms", "memory_limit_mb", "comparison_mode", "float_tolerance", "stop_on_first_fail",
            "marks", "public_tests_count", "test_weight_percent", "ai_weight_percent", "marking_notes",
        ]
        widgets = {
            "statement": forms.Textarea(attrs={"rows": 12}),
            "input_format": forms.Textarea(attrs={"rows": 3}),
            "output_format": forms.Textarea(attrs={"rows": 3}),
            "constraints": forms.Textarea(attrs={"rows": 3}),
            "marking_notes": forms.Textarea(attrs={"rows": 4}),
        }
        labels = {
            "time_limit_ms": "Time limit (milliseconds)",
            "memory_limit_mb": "Memory limit (MB)",
            "stop_on_first_fail": "Stop judging at the first failed test case",
            "public_tests_count": "Public test cases count toward the score",
            "test_weight_percent": "Test cases weight (%)",
            "ai_weight_percent": "AI judge weight (%)",
        }
        help_texts = {
            "slug": "Used in web addresses. Leave empty to create it from the title.",
            "tags": "Comma-separated, e.g. arrays, sorting",
            "statement": "Markdown. Shown to students.",
            "input_format": "Markdown.",
            "output_format": "Markdown.",
            "constraints": "Markdown.",
            "float_tolerance": "Only used with the \"Numbers with a tolerance\" comparison mode.",
            "test_weight_percent": "Test cases weight + AI judge weight must be 100.",
            "marking_notes": "Instructions for the AI judge (not shown to students). May be empty.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].required = False

    def grouped_fields(self):
        """[(group title, [bound fields]), ...] for the template."""
        return [(title, [self[name] for name in names]) for title, names in self.FIELD_GROUPS]

    def advanced_groups(self):
        """The groups inside "Advanced settings", same shape as grouped_fields()."""
        return [(title, [self[name] for name in names]) for title, names in self.ADVANCED_GROUPS]

    def advanced_has_errors(self):
        """True if a field inside "Advanced settings" has an error (the section is then shown open)."""
        return any(self[name].errors for _, names in self.ADVANCED_GROUPS for name in names)

    def clean_slug(self):
        slug = self.cleaned_data.get("slug")
        if slug:
            return slug  # Django checks that it is unique.
        # Build a slug from the title and add -2, -3, ... until it is unique.
        base = slugify(self.cleaned_data.get("title", ""))[:180] or "problem"
        slug, number = base, 2
        while Problem.objects.filter(slug=slug).exclude(pk=self.instance.pk).exists():
            slug = f"{base}-{number}"
            number += 1
        return slug

    def clean_tags(self):
        # " Arrays,sorting , ,arrays" -> "arrays, sorting"
        tags = []
        for tag in self.cleaned_data["tags"].split(","):
            tag = tag.strip().lower()
            if tag and tag not in tags:
                tags.append(tag)
        result = ", ".join(tags)
        if len(result) > 255:
            raise forms.ValidationError("Too many tags (255 characters at most).")
        return result


class TestCaseForm(BootstrapFormMixin, forms.ModelForm):
    # strip=False: spaces and newlines at the start/end can matter for a program.
    input_data = forms.CharField(
        label="Input", required=False, strip=False, max_length=MAX_TEST_DATA_CHARS,
        widget=forms.Textarea(attrs={"rows": 8, **MONOSPACE}),
    )
    expected_output = forms.CharField(
        label="Expected output", required=False, strip=False, max_length=MAX_TEST_DATA_CHARS,
        widget=forms.Textarea(attrs={"rows": 8, **MONOSPACE}),
    )

    class Meta:
        model = TestCase
        fields = ["input_data", "expected_output", "is_hidden", "weight", "order"]
        labels = {"is_hidden": "Hidden (never shown to students)"}
        help_texts = {"order": "Test cases run in this order (lowest first)."}

    def clean_input_data(self):
        return normalize_newlines(self.cleaned_data["input_data"])

    def clean_expected_output(self):
        return normalize_newlines(self.cleaned_data["expected_output"])


class TestCaseUploadForm(BootstrapFormMixin, forms.Form):
    json_file = forms.FileField(label="JSON file")
    replace_existing = forms.BooleanField(
        label="Delete all existing test cases of this problem first", required=False
    )

    def clean_json_file(self):
        uploaded = self.cleaned_data["json_file"]
        if not uploaded.name.lower().endswith(".json"):
            raise forms.ValidationError("Please upload a .json file.")
        if uploaded.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError(f"The file is too large (maximum {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
        # Raises ValidationError with a clear message for every problem found.
        self.test_cases = parse_test_cases_json(uploaded.read())
        return uploaded


class StarterCodeForm(BootstrapFormMixin, forms.Form):
    """One text box per language. An empty box removes that language's starter code."""

    def __init__(self, *args, problem, **kwargs):
        super().__init__(*args, **kwargs)
        existing = {starter.language: starter.code for starter in problem.starter_codes.all()}
        for language, label in LANGUAGES:
            self.fields[language] = forms.CharField(
                label=label, required=False, strip=False, max_length=MAX_CODE_CHARS,
                initial=existing.get(language, ""),
                widget=forms.Textarea(attrs={"rows": 8, **MONOSPACE}),
            )
        self.style_fields()  # Style the fields added above.

    def clean(self):
        cleaned = super().clean()
        for language in Language.values:
            if language in cleaned:
                cleaned[language] = normalize_newlines(cleaned[language])
        return cleaned


class ReferenceSolutionForm(BootstrapFormMixin, forms.ModelForm):
    code = forms.CharField(
        max_length=MAX_CODE_CHARS, widget=forms.Textarea(attrs={"rows": 12, **MONOSPACE})
    )

    class Meta:
        model = ReferenceSolution
        fields = ["language", "code"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Enabled languages only; a saved solution keeps its language even if it was turned off later.
        self.saved_language = self.instance.language if self.instance.pk else ""
        keep = [self.saved_language] if self.saved_language else []
        self.fields["language"].choices = enabled_language_choices(keep=keep)
        self.fields["language"].error_messages["invalid_choice"] = (
            "This language is turned off on this platform. Choose another language."
        )

    def clean_code(self):
        return normalize_newlines(self.cleaned_data["code"])


# --- Exams ("Tests" in the UI) ----------------------------------------------------

class ExamForm(BootstrapFormMixin, forms.ModelForm):
    # The fields shown at the top of the page, in order (problems come after).
    MAIN_FIELDS = [
        "title", "description", "opens_at", "closes_at", "duration_minutes", "allowed_languages",
        "max_submissions_per_problem", "during_test_feedback", "scoring_mode", "counted_submission",
        "wrong_attempt_penalty", "exam_password", "remove_password", "assigned_students",
    ]

    # Longer labels for the "During the test, students see" choices (the model keeps the short names).
    FEEDBACK_CHOICES = [
        (Exam.DuringTestFeedback.FULL,
         "Full results: the verdict and the result of every test (hidden tests show only their verdict)"),
        (Exam.DuringTestFeedback.VERDICT,
         "Verdict only: the verdict and how many tests passed, without the per-test details"),
        (Exam.DuringTestFeedback.SUBMITTED,
         'Only "Submitted": no verdict at all until you release the results'),
    ]

    allowed_languages = forms.MultipleChoiceField(
        choices=LANGUAGES, widget=forms.CheckboxSelectMultiple, label="Allowed languages"
    )
    exam_password = forms.CharField(
        label="Password (optional)",
        required=False,
        min_length=4,
        max_length=128,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Students must type this to start the test. Stored hashed.",
    )
    assigned_students = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),  # Set in __init__.
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 8}),
        help_text="Hold Ctrl (Cmd on Mac) to select more than one.",
    )

    class Meta:
        model = Exam
        fields = [
            "title", "description", "opens_at", "closes_at", "duration_minutes", "allowed_languages",
            "max_submissions_per_problem", "during_test_feedback", "scoring_mode", "counted_submission",
            "wrong_attempt_penalty", "assigned_students",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            # min/max keep the browser's picker to 4-digit years; the server checks the same range (Exam.clean).
            "opens_at": forms.DateTimeInput(attrs={"type": "datetime-local", **DATETIME_RANGE}, format="%Y-%m-%dT%H:%M"),
            "closes_at": forms.DateTimeInput(attrs={"type": "datetime-local", **DATETIME_RANGE}, format="%Y-%m-%dT%H:%M"),
            "during_test_feedback": forms.RadioSelect,
        }
        labels = {
            "max_submissions_per_problem": "Submission limit per problem",
            "wrong_attempt_penalty": "Penalty per wrong attempt (%)",
        }
        help_texts = {
            "opens_at": f"Pakistan time (Asia/Karachi). Years {EXAM_MIN_YEAR} to {EXAM_MAX_YEAR}.",
            "closes_at": "Pakistan time (Asia/Karachi). Must be after the opening time.",
            "during_test_feedback": (
                "What students see after each Submit while the test is running. Once you release the results "
                "and their test is over, they see the full results. Run (examples and custom input) always shows its results."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        exam = self.instance

        for name in ("opens_at", "closes_at"):
            self.fields[name].error_messages["invalid"] = DATETIME_INVALID
        self.fields["during_test_feedback"].choices = self.FEEDBACK_CHOICES
        # The page always sends a choice (one radio button is always selected). A post
        # without it keeps the saved choice (or "Verdict only", the default, for a new test).
        self.fields["during_test_feedback"].required = False

        # Active students, plus any inactive ones already assigned (so saving
        # the form does not silently remove them).
        student_filter = Q(is_active=True)
        if exam.pk:
            student_filter |= Q(pk__in=exam.assigned_students.values("pk"))
        self.fields["assigned_students"].queryset = (
            User.objects.filter(student_filter, role=User.Role.STUDENT).order_by("last_name", "first_name", "email")
        )

        # Only the languages the admin has enabled. A saved test keeps languages
        # that were turned off later (marked "turned off"), but none can be added.
        self.saved_languages = list(exam.allowed_languages) if exam.pk else []
        self.fields["allowed_languages"].choices = enabled_language_choices(keep=self.saved_languages)

        if exam.has_password:
            self.fields["exam_password"].label = "New password (optional)"
            self.fields["exam_password"].help_text = "This test has a password. Leave empty to keep it."
            self.fields["remove_password"] = forms.BooleanField(label="Remove the password", required=False)

        # One checkbox and one order box per problem that can be picked:
        # published problems, plus problems already in this test (which stay
        # even if they were archived later).
        self.current_orders = {}
        if exam.pk:
            self.current_orders = dict(exam.exam_problems.values_list("problem_id", "order"))
        self.available_problems = list(
            Problem.objects.filter(Q(status=Problem.Status.PUBLISHED) | Q(pk__in=list(self.current_orders)))
            .order_by("title")
        )
        for problem in self.available_problems:
            self.fields[f"problem_{problem.pk}"] = forms.BooleanField(
                required=False, initial=problem.pk in self.current_orders, label=problem.title
            )
            self.fields[f"order_{problem.pk}"] = forms.IntegerField(
                required=False, min_value=1, max_value=999, initial=self.current_orders.get(problem.pk),
                label=f"Order of {problem.title}",
                widget=forms.NumberInput(attrs={"style": "width: 6rem"}),
            )

        self.style_fields()  # Style the fields added above.

    def clean_during_test_feedback(self):
        value = self.cleaned_data.get("during_test_feedback")
        if value:
            return value
        # Not sent: keep the saved value (a new test gets the model default, "verdict").
        return self.instance.during_test_feedback or Exam.DuringTestFeedback.VERDICT

    def main_fields(self):
        return [self[name] for name in self.MAIN_FIELDS if name in self.fields]

    def clean_allowed_languages(self):
        languages = self.cleaned_data["allowed_languages"]
        enabled = enabled_languages()
        added_off = [code for code in languages if code not in enabled and code not in self.saved_languages]
        if added_off:
            raise forms.ValidationError("A language that is turned off on this platform cannot be added.")
        if not any(code in enabled for code in languages):
            raise forms.ValidationError("Choose at least one language that is turned on.")
        return languages

    def problem_rows(self):
        """[(problem, checkbox, order box), ...] for the template."""
        return [
            (problem, self[f"problem_{problem.pk}"], self[f"order_{problem.pk}"])
            for problem in self.available_problems
        ]

    def clean(self):
        cleaned = super().clean()

        selected = []
        for problem in self.available_problems:
            if not cleaned.get(f"problem_{problem.pk}"):
                continue
            is_new = problem.pk not in self.current_orders
            if is_new and problem.status != Problem.Status.PUBLISHED:
                self.add_error(None, f'"{problem.title}" is not published, so it cannot be added.')
                continue
            # Problems without an order number go to the end.
            order = cleaned.get(f"order_{problem.pk}") or 10_000
            selected.append((order, problem.title, problem))

        if not selected:
            self.add_error(None, "Choose at least one problem.")

        # Sort by the teacher's order number, then by title.
        self.selected_problems = [problem for _, _, problem in sorted(selected, key=lambda row: row[:2])]
        return cleaned

    def save(self, commit=True):
        # Always saves (the view never passes commit=False).
        exam = super().save(commit=False)

        if self.cleaned_data.get("remove_password"):
            exam.password = ""
        elif self.cleaned_data.get("exam_password"):
            exam.set_password(self.cleaned_data["exam_password"])

        exam.save()
        self.save_m2m()  # Saves assigned_students.

        # Save the chosen problems as 1, 2, 3, ... Rows are updated in place
        # (not deleted and re-created) so later data can safely point to them.
        exam.exam_problems.exclude(problem__in=self.selected_problems).delete()
        for position, problem in enumerate(self.selected_problems, start=1):
            ExamProblem.objects.update_or_create(exam=exam, problem=problem, defaults={"order": position})
        return exam

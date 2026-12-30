"""Forms of the admin tools (dashboard/admin_views.py). Every value is checked here, on the server."""
from django import forms

from accounts.forms import BootstrapFormMixin
from core.models import AuditLog, PlatformSettings
from problems.constants import LANGUAGES
from problems.models import EXAM_MAX_YEAR, EXAM_MIN_YEAR, Exam

from .student_import import MAX_IMPORT_BYTES

DATE_RANGE = {"min": f"{EXAM_MIN_YEAR}-01-01", "max": f"{EXAM_MAX_YEAR}-12-31"}


class StudentImportForm(BootstrapFormMixin, forms.Form):
    csv_file = forms.FileField(
        label="CSV file",
        help_text="UTF-8, at most 1 MB and 500 students. Columns: name, email (header row required).",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
    )

    def clean_csv_file(self):
        uploaded = self.cleaned_data["csv_file"]
        if not uploaded.name.lower().endswith(".csv"):
            raise forms.ValidationError("Please upload a .csv file.")
        # The size is checked before the file is read.
        if uploaded.size > MAX_IMPORT_BYTES:
            raise forms.ValidationError("The file is too large (at most 1 MB).")
        return uploaded


class StudentImportConfirmForm(BootstrapFormMixin, forms.Form):
    """Only the preview's id and the optional test: the rows themselves stay in the session."""

    token = forms.CharField(widget=forms.HiddenInput, max_length=64)
    exam = forms.ModelChoiceField(
        queryset=Exam.objects.none(),  # Set in __init__.
        required=False,
        label="Also assign the new students to a test (optional)",
        empty_label="No test",
        help_text="If the test is published, they get the \"test assigned\" email (never twice).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["exam"].queryset = Exam.objects.order_by("-opens_at", "title")
        self.fields["exam"].label_from_instance = (
            lambda exam: f"{exam.title} ({'published' if exam.is_published else 'not published'})"
        )


class PlatformSettingsForm(BootstrapFormMixin, forms.ModelForm):
    enabled_languages = forms.MultipleChoiceField(
        choices=LANGUAGES,
        widget=forms.CheckboxSelectMultiple,
        label="Enabled languages",
        help_text="A language that is turned off cannot be chosen for new tests, Run, Submit or Try code. "
                  "Existing problems and tests keep their data.",
        error_messages={"required": "Keep at least one language enabled."},
    )

    # The groups of fields shown on the page, in order.
    FIELD_GROUPS = [
        ("Languages", ["enabled_languages"]),
        ("Defaults for new problems and tests",
         ["default_time_limit_ms", "default_memory_limit_mb", "default_max_submissions"]),
        ("AI", ["ai_judge_enabled", "ai_feedback_to_students_default"]),
        ("Run rate limit (per user)", ["run_rate_limit_per_minute", "run_rate_limit_per_hour"]),
    ]

    class Meta:
        model = PlatformSettings
        fields = [
            "enabled_languages", "default_time_limit_ms", "default_memory_limit_mb", "default_max_submissions",
            "ai_judge_enabled", "ai_feedback_to_students_default",
            "run_rate_limit_per_minute", "run_rate_limit_per_hour",
        ]
        labels = {
            "default_time_limit_ms": "Time limit (milliseconds)",
            "default_memory_limit_mb": "Memory limit (MB)",
            "default_max_submissions": "Submission limit per problem",
            "ai_judge_enabled": "AI judge enabled",
            "ai_feedback_to_students_default": "Show AI feedback to students (default for new tests)",
            "run_rate_limit_per_minute": "Runs per minute",
            "run_rate_limit_per_hour": "Runs per hour",
        }
        help_texts = {
            "default_time_limit_ms": "100 to 10,000.",
            "default_memory_limit_mb": "32 to 1,024.",
            "default_max_submissions": "1 to 100.",
            "ai_judge_enabled": "Students' Submits get a second opinion from the AI judge, and teachers can use "
                                '"Suggest test cases with AI". It also needs AI_PROVIDER, AI_API_KEY and AI_MODEL in .env.',
            "run_rate_limit_per_minute": "0 switches this limit off. At most 1,000.",
            "run_rate_limit_per_hour": "0 switches this limit off. At most 10,000.",
        }

    def grouped_fields(self):
        return [(title, [self[name] for name in names]) for title, names in self.FIELD_GROUPS]

    def clean_enabled_languages(self):
        languages = self.cleaned_data["enabled_languages"]
        if not languages:
            raise forms.ValidationError("Keep at least one language enabled.")
        # Stored in the order of LANGUAGES, without duplicates.
        return [code for code, _ in LANGUAGES if code in languages]

    def clean(self):
        cleaned = super().clean()
        per_minute = cleaned.get("run_rate_limit_per_minute")
        per_hour = cleaned.get("run_rate_limit_per_hour")
        if per_minute and per_hour and per_minute > per_hour:
            self.add_error("run_rate_limit_per_hour", "Must be at least the number of runs per minute.")
        return cleaned


class AuditFilterForm(BootstrapFormMixin, forms.Form):
    """GET filters of the audit log page. Invalid values are ignored (the field shows an error)."""

    action = forms.ChoiceField(required=False, label="Action")
    actor = forms.CharField(required=False, max_length=100, label="Actor",
                            widget=forms.TextInput(attrs={"placeholder": "Name or email"}))
    # min/max: 4-digit years only in the browser's date picker; clean() checks the same range.
    date_from = forms.DateField(required=False, label="From", widget=forms.DateInput(attrs={"type": "date", **DATE_RANGE}))
    date_to = forms.DateField(required=False, label="To", widget=forms.DateInput(attrs={"type": "date", **DATE_RANGE}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = dict(AuditLog.Action.choices)
        present = AuditLog.objects.order_by("action").values_list("action", flat=True).distinct()
        self.fields["action"].choices = [("", "All actions")] + [(code, labels.get(code, code)) for code in present]

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        for name in ("date_from", "date_to"):
            value = cleaned.get(name)
            if value and not EXAM_MIN_YEAR <= value.year <= EXAM_MAX_YEAR:
                self.add_error(name, f"The year must be between {EXAM_MIN_YEAR} and {EXAM_MAX_YEAR}.")
                cleaned[name] = None
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            self.add_error("date_to", "Must be on or after the From date.")
        return cleaned

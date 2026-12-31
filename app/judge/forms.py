from django import forms

from accounts.forms import BootstrapFormMixin
from core.platform import enabled_language_choices
from problems.constants import LANGUAGES, MAX_CODE_CHARS, MAX_TEST_DATA_CHARS
from problems.test_case_json import normalize_newlines

from .models import Submission


class TryCodeForm(BootstrapFormMixin, forms.Form):
    """The teacher's "Try code" box on the problem page."""

    language = forms.ChoiceField(choices=LANGUAGES)
    code = forms.CharField(
        max_length=MAX_CODE_CHARS,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 14, "class": "font-monospace", "spellcheck": "false"}),
    )
    custom_input = forms.CharField(
        label="Custom input (optional, only used by Run)",
        required=False,
        strip=False,
        max_length=MAX_TEST_DATA_CHARS,
        widget=forms.Textarea(attrs={"rows": 4, "class": "font-monospace", "spellcheck": "false"}),
    )
    # Set by the button that was clicked: "run" or "submit".
    kind = forms.ChoiceField(choices=Submission.Kind.choices)

    def __init__(self, *args, **kwargs):
        # The problem page also shows the reference solution form, which has
        # "language" and "code" fields too. Own ids (id_try_language, ...) keep
        # every id on the page unique; the field names (and so the POST data) stay the same.
        kwargs.setdefault("auto_id", "id_try_%s")
        super().__init__(*args, **kwargs)
        # Only the languages the admin has enabled (/manage/settings/).
        self.fields["language"].choices = enabled_language_choices()
        self.fields["language"].error_messages["invalid_choice"] = (
            "This language is turned off on this platform. Choose another language."
        )

    def clean_code(self):
        code = normalize_newlines(self.cleaned_data["code"])
        if not code.strip():
            raise forms.ValidationError("Write some code first.")
        return code

    def clean_custom_input(self):
        return normalize_newlines(self.cleaned_data["custom_input"])

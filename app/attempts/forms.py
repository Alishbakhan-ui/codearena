from django import forms

from accounts.forms import BootstrapFormMixin
from judge.forms import TryCodeForm
from problems.constants import LANGUAGES, MAX_CODE_CHARS
from problems.test_case_json import normalize_newlines


class JoinForm(BootstrapFormMixin, forms.Form):
    access_code = forms.CharField(
        max_length=20,
        widget=forms.TextInput(attrs={
            "autofocus": True, "autocomplete": "off", "spellcheck": "false", "autocapitalize": "characters",
            "placeholder": "e.g. 7KQ2M9XA", "class": "ca-code-field",
        }),
        help_text="The 8-character code your teacher gave you.",
    )
    password = forms.CharField(
        label="Test password",
        required=False,
        max_length=128,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
        help_text="Only if your teacher gave you one.",
    )


def _language_choices(languages):
    names = dict(LANGUAGES)
    return [(code, names[code]) for code in languages if code in names]


class StudentCodeForm(TryCodeForm):
    """Run / Submit on the solve page. Only the test's allowed languages are accepted."""

    def __init__(self, *args, languages, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["language"].choices = _language_choices(languages)


class DraftForm(forms.Form):
    """Autosave of the editor. Empty code is allowed (the student may clear the editor)."""

    language = forms.ChoiceField(choices=LANGUAGES)
    code = forms.CharField(required=False, strip=False, max_length=MAX_CODE_CHARS)

    def __init__(self, *args, languages, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["language"].choices = _language_choices(languages)

    def clean_code(self):
        return normalize_newlines(self.cleaned_data["code"])

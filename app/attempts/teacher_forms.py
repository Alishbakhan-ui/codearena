"""Forms of the teacher's results pages (task 5B)."""
from django import forms

from accounts.forms import BootstrapFormMixin

from .models import ExamAttempt


class ScoreOverrideForm(BootstrapFormMixin, forms.Form):
    new_score = forms.FloatField(label="New score", min_value=0)
    reason = forms.CharField(
        label="Reason", max_length=1000, widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Required. Kept with the override in the history.",
    )

    def __init__(self, *args, marks, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_score"] = forms.FloatField(
            label=f"New score (0 to {marks})", min_value=0, max_value=marks,
            widget=forms.NumberInput(attrs={"step": "0.01", "min": "0", "max": str(marks)}),
        )
        self.style_fields()

    def clean_new_score(self):
        return round(self.cleaned_data["new_score"], 2)


class SubmissionFeedbackForm(BootstrapFormMixin, forms.Form):
    feedback = forms.CharField(
        label="Feedback on this submission", required=False, max_length=5000,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text="The student sees it only after you release the results.",
    )


class AttemptCommentForm(BootstrapFormMixin, forms.Form):
    comment = forms.CharField(
        label="Overall comment", required=False, max_length=5000,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text="The student sees it only after you release the results.",
    )


class FlagReviewForm(BootstrapFormMixin, forms.Form):
    """Two submit buttons (name="decision") choose Clear or Keep."""

    decision = forms.ChoiceField(choices=ExamAttempt.FlagDecision.choices)
    note = forms.CharField(
        label="Note", max_length=500, widget=forms.TextInput(attrs={"placeholder": "e.g. Checked with the student"}),
        help_text="A short note for yourself and other teachers. The student does not see it.",
    )

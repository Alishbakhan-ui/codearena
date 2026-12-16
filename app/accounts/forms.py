from django import forms
from django.contrib.auth.forms import BaseUserCreationForm, PasswordResetForm, SetPasswordForm

from notifications.emails import queue_email
from notifications.models import EmailLog

from .models import User


class BootstrapFormMixin:
    """Add Bootstrap CSS classes to every field, so templates stay simple."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class


class LoginForm(BootstrapFormMixin, forms.Form):
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class RegisterForm(BootstrapFormMixin, BaseUserCreationForm):
    """Student sign-up form. Django checks the passwords match and are strong."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class QueuedPasswordResetForm(BootstrapFormMixin, PasswordResetForm):
    """Django's password reset form, but the email goes through Celery."""

    def get_users(self, email):
        # Django's default skips users without a usable password. We include
        # them so invited users who lost their invitation can still get a link.
        return User.objects.filter(email__iexact=email, is_active=True)

    def send_mail(self, subject_template_name, email_template_name, context,
                  from_email, to_email, html_email_template_name=None):
        queue_email(
            to_email=to_email,
            subject="Reset your CodeArena password",
            template_name="emails/password_reset.txt",
            context=context,
            email_type=EmailLog.Type.PASSWORD_RESET,
        )


class StyledSetPasswordForm(BootstrapFormMixin, SetPasswordForm):
    """Django's 'choose a new password' form with Bootstrap classes."""

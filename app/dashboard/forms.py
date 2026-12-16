from django import forms

from accounts.forms import BootstrapFormMixin
from accounts.models import User


class UserCreateForm(BootstrapFormMixin, forms.ModelForm):
    """Admin creates a teacher or student. They set their own password via the welcome email."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "role")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        # Admins can only create teachers and students here.
        self.fields["role"].choices = [
            (User.Role.TEACHER, User.Role.TEACHER.label),
            (User.Role.STUDENT, User.Role.STUDENT.label),
        ]

    def clean_email(self):
        return self.cleaned_data["email"].lower()

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_unusable_password()
        user.is_email_verified = False  # Becomes True when they use the welcome link.
        if commit:
            user.save()
        return user


class UserEditForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "role")

    def __init__(self, *args, editing_self=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.editing_self = editing_self

    def clean_email(self):
        return self.cleaned_data["email"].lower()

    def clean_role(self):
        role = self.cleaned_data["role"]
        if self.editing_self and role != User.Role.ADMIN:
            raise forms.ValidationError("You cannot remove the admin role from your own account.")
        return role

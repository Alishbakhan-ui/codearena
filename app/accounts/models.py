from django.contrib.auth.models import AbstractUser
from django.db import models

from .managers import UserManager


class User(AbstractUser):
    """A CodeArena user. People log in with their email address."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        TEACHER = "teacher", "Teacher"
        STUDENT = "student", "Student"

    # Remove the username field that AbstractUser normally has.
    username = None

    email = models.EmailField("email address", unique=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STUDENT)
    is_email_verified = models.BooleanField(default=False)
    # is_active (from AbstractUser) is used to deactivate accounts.

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []  # Extra fields `createsuperuser` asks for.

    objects = UserManager()

    def save(self, *args, **kwargs):
        # Store emails in lower case so "Ali@x.com" and "ali@x.com" are the same user.
        self.email = self.email.lower()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name() or self.email

    def __str__(self):
        return self.email

from django.db import models


class EmailLog(models.Model):
    """One row for every attempt to send an email (success or failure)."""

    class Type(models.TextChoices):
        WELCOME = "welcome", "Welcome / invitation"
        VERIFICATION = "verification", "Email verification"
        PASSWORD_RESET = "password_reset", "Password reset"
        RESULTS = "results", "Test results released"
        TEST_ASSIGNED = "test_assigned", "Test assigned"
        TEST_REMINDER = "test_reminder", "Test reminder"
        SUBMISSION_RECEIVED = "submission_received", "Submission received"

    class Status(models.TextChoices):
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    to_email = models.EmailField()
    subject = models.CharField(max_length=255)
    email_type = models.CharField(max_length=30, choices=Type.choices)
    status = models.CharField(max_length=10, choices=Status.choices)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_email_type_display()} to {self.to_email} ({self.status})"

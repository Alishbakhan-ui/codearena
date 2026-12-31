"""Task 5C-2: email types for "test assigned", "test reminder" and "submission received"."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0002_emaillog_results_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="emaillog",
            name="email_type",
            field=models.CharField(
                choices=[
                    ("welcome", "Welcome / invitation"),
                    ("verification", "Email verification"),
                    ("password_reset", "Password reset"),
                    ("results", "Test results released"),
                    ("test_assigned", "Test assigned"),
                    ("test_reminder", "Test reminder"),
                    ("submission_received", "Submission received"),
                ],
                max_length=30,
            ),
        ),
    ]

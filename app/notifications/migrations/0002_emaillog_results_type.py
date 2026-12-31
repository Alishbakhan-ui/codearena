"""Task 5B: a new email type for "results released"."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0001_initial"),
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
                ],
                max_length=30,
            ),
        ),
    ]

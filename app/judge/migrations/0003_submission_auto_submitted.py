"""Task 5C-2: Submission.auto_submitted (made by the auto-submit when the test time ran out)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("judge", "0002_feedback_and_judge_history"),
    ]

    operations = [
        migrations.AddField(
            model_name="submission",
            name="auto_submitted",
            field=models.BooleanField(default=False),
        ),
    ]

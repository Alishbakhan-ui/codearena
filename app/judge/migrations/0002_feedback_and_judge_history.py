"""Task 5B: teacher feedback on submissions, and SubmissionJudgeHistory (kept on rejudge)."""
import django.db.models.deletion
from django.db import migrations, models

VERDICT_CHOICES = [
    ("AC", "Accepted"),
    ("WA", "Wrong Answer"),
    ("CE", "Compilation Error"),
    ("RE", "Runtime Error"),
    ("TLE", "Time Limit Exceeded"),
    ("MLE", "Memory Limit Exceeded"),
    ("OLE", "Output Limit Exceeded"),
    ("IE", "Internal Error"),
]


class Migration(migrations.Migration):

    dependencies = [
        ("judge", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="submission",
            name="teacher_feedback",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="submission",
            name="feedback_updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="SubmissionJudgeHistory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("verdict", models.CharField(blank=True, choices=VERDICT_CHOICES, max_length=3)),
                ("test_score", models.FloatField(blank=True, null=True)),
                ("judged_at", models.DateTimeField()),
                (
                    "submission",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="judge_history",
                        to="judge.submission",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "submission judge history",
                "ordering": ["-judged_at", "-id"],
            },
        ),
    ]

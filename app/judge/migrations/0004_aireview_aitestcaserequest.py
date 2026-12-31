"""Task 6: the AI judge's review of a Submit, and the AI test case helper's runs."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("judge", "0003_submission_auto_submitted"),
        ("problems", "0005_exam_during_test_feedback"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AIReview",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "status",
                    models.CharField(
                        choices=[("pending", "Pending"), ("done", "Done"), ("failed", "Failed"), ("skipped", "Skipped")],
                        default="pending",
                        max_length=10,
                    ),
                ),
                ("run_id", models.CharField(blank=True, max_length=32)),
                ("prompt_version", models.CharField(blank=True, max_length=20)),
                ("provider", models.CharField(blank=True, max_length=20)),
                ("model", models.CharField(blank=True, max_length=100)),
                (
                    "assessment",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("correct", "Correct"),
                            ("partially_correct", "Partly correct"),
                            ("incorrect", "Incorrect"),
                            ("suspicious", "Suspicious"),
                        ],
                        max_length=20,
                    ),
                ),
                ("score", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("reasoning", models.TextField(blank=True)),
                ("issues", models.JSONField(blank=True, default=list)),
                ("time_complexity", models.CharField(blank=True, max_length=100)),
                ("space_complexity", models.CharField(blank=True, max_length=100)),
                (
                    "code_quality_rating",
                    models.CharField(
                        blank=True,
                        choices=[("poor", "Poor"), ("fair", "Fair"), ("good", "Good"), ("excellent", "Excellent")],
                        max_length=10,
                    ),
                ),
                ("code_quality_comments", models.TextField(blank=True)),
                ("hard_coded_suspected", models.BooleanField(default=False)),
                ("prompt_injection_detected", models.BooleanField(default=False)),
                ("confidence", models.FloatField(blank=True, null=True)),
                ("flag_reason", models.CharField(blank=True, max_length=300)),
                ("raw_response", models.TextField(blank=True)),
                ("error_message", models.CharField(blank=True, max_length=300)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "submission",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="ai_review",
                        to="judge.submission",
                    ),
                ),
            ],
            options={
                "verbose_name": "AI review",
            },
        ),
        migrations.CreateModel(
            name="AITestCaseRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Running"),
                            ("done", "Ready for review"),
                            ("failed", "Failed"),
                            ("added", "Added"),
                        ],
                        default="pending",
                        max_length=10,
                    ),
                ),
                ("prompt_version", models.CharField(blank=True, max_length=20)),
                ("provider", models.CharField(blank=True, max_length=20)),
                ("model", models.CharField(blank=True, max_length=100)),
                ("suggestions", models.JSONField(blank=True, default=list)),
                ("discarded", models.JSONField(blank=True, default=list)),
                ("error_message", models.CharField(blank=True, max_length=300)),
                ("added_count", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "problem",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="ai_test_case_requests",
                        to="problems.problem",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "AI test case request",
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]

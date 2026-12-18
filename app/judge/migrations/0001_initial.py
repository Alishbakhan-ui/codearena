import django.db.models.deletion
from django.conf import settings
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

    initial = True

    dependencies = [
        ("problems", "0002_languages_python_c_cpp"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Submission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "language",
                    models.CharField(choices=[("python", "Python 3"), ("c", "C"), ("cpp", "C++")], max_length=10),
                ),
                ("code", models.TextField()),
                (
                    "kind",
                    models.CharField(
                        choices=[("run", "Run (public tests)"), ("submit", "Submit (all tests)")],
                        default="submit",
                        max_length=10,
                    ),
                ),
                ("custom_input", models.TextField(blank=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("queued", "Queued"),
                            ("running", "Running"),
                            ("finished", "Finished"),
                            ("internal_error", "Internal error"),
                        ],
                        default="queued",
                        max_length=20,
                    ),
                ),
                ("verdict", models.CharField(blank=True, choices=VERDICT_CHOICES, max_length=3)),
                ("passed_count", models.PositiveIntegerField(default=0)),
                ("total_count", models.PositiveIntegerField(default=0)),
                ("max_time_ms", models.PositiveIntegerField(default=0)),
                ("max_memory_kb", models.PositiveIntegerField(default=0)),
                ("compile_output", models.TextField(blank=True)),
                ("test_score", models.FloatField(blank=True, null=True)),
                ("ai_score", models.FloatField(blank=True, null=True)),
                ("final_score", models.FloatField(blank=True, null=True)),
                ("flagged_for_review", models.BooleanField(default=False)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "exam",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="submissions",
                        to="problems.exam",
                    ),
                ),
                (
                    "problem",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="submissions",
                        to="problems.problem",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="submissions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["user", "problem", "status"], name="submission_in_progress_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="TestResult",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_custom_input", models.BooleanField(default=False)),
                ("is_hidden", models.BooleanField(default=False)),
                ("verdict", models.CharField(blank=True, choices=VERDICT_CHOICES, max_length=3)),
                ("time_ms", models.PositiveIntegerField(default=0)),
                ("memory_kb", models.PositiveIntegerField(default=0)),
                ("exit_code", models.IntegerField(blank=True, null=True)),
                ("actual_output", models.TextField(blank=True)),
                ("stderr", models.TextField(blank=True)),
                (
                    "submission",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="results",
                        to="judge.submission",
                    ),
                ),
                (
                    "test_case",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to="problems.testcase",
                    ),
                ),
            ],
            options={
                "ordering": ["id"],
            },
        ),
    ]

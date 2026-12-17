import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import problems.constants


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Problem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200)),
                ("slug", models.SlugField(max_length=200, unique=True)),
                ("statement", models.TextField()),
                ("input_format", models.TextField(blank=True)),
                ("output_format", models.TextField(blank=True)),
                ("constraints", models.TextField(blank=True)),
                (
                    "difficulty",
                    models.CharField(
                        choices=[("easy", "Easy"), ("medium", "Medium"), ("hard", "Hard")],
                        default="easy",
                        max_length=10,
                    ),
                ),
                ("tags", models.CharField(blank=True, max_length=255)),
                (
                    "time_limit_ms",
                    models.PositiveIntegerField(
                        default=2000,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(10000),
                        ],
                    ),
                ),
                (
                    "memory_limit_mb",
                    models.PositiveIntegerField(
                        default=256,
                        validators=[
                            django.core.validators.MinValueValidator(32),
                            django.core.validators.MaxValueValidator(1024),
                        ],
                    ),
                ),
                (
                    "comparison_mode",
                    models.CharField(
                        choices=[
                            ("exact", "Exact match"),
                            ("ignore_trailing_whitespace", "Ignore trailing whitespace"),
                            ("token", "Token by token"),
                            ("float_tolerance", "Numbers with a tolerance"),
                        ],
                        default="ignore_trailing_whitespace",
                        max_length=30,
                    ),
                ),
                (
                    "float_tolerance",
                    models.FloatField(
                        default=1e-06,
                        validators=[
                            django.core.validators.MinValueValidator(0.0),
                            django.core.validators.MaxValueValidator(1.0),
                        ],
                    ),
                ),
                ("stop_on_first_fail", models.BooleanField(default=False)),
                (
                    "marks",
                    models.PositiveIntegerField(
                        default=100,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(1000),
                        ],
                    ),
                ),
                ("public_tests_count", models.BooleanField(default=True)),
                (
                    "test_weight_percent",
                    models.PositiveSmallIntegerField(
                        default=80, validators=[django.core.validators.MaxValueValidator(100)]
                    ),
                ),
                (
                    "ai_weight_percent",
                    models.PositiveSmallIntegerField(
                        default=20, validators=[django.core.validators.MaxValueValidator(100)]
                    ),
                ),
                ("marking_notes", models.TextField(blank=True)),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("published", "Published"), ("archived", "Archived")],
                        default="draft",
                        max_length=20,
                    ),
                ),
                (
                    "reference_check_status",
                    models.CharField(
                        choices=[("not_checked", "Not checked"), ("passed", "Passed"), ("failed", "Failed")],
                        default="not_checked",
                        max_length=20,
                    ),
                ),
                ("reference_check_report", models.JSONField(blank=True, default=dict)),
                ("reference_checked_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        limit_choices_to={"role__in": ["teacher", "admin"]},
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="problems_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="Exam",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200)),
                ("description", models.TextField(blank=True)),
                ("opens_at", models.DateTimeField()),
                ("closes_at", models.DateTimeField()),
                (
                    "duration_minutes",
                    models.PositiveIntegerField(
                        default=60,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(1440),
                        ],
                    ),
                ),
                ("allowed_languages", models.JSONField(default=problems.constants.default_allowed_languages)),
                (
                    "max_submissions_per_problem",
                    models.PositiveIntegerField(
                        default=10,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(100),
                        ],
                    ),
                ),
                (
                    "scoring_mode",
                    models.CharField(
                        choices=[("partial", "Partial marks"), ("all_or_nothing", "All or nothing")],
                        default="partial",
                        max_length=20,
                    ),
                ),
                (
                    "counted_submission",
                    models.CharField(
                        choices=[("best", "Best submission"), ("last", "Last submission")],
                        default="best",
                        max_length=10,
                    ),
                ),
                (
                    "wrong_attempt_penalty",
                    models.PositiveSmallIntegerField(
                        default=0, validators=[django.core.validators.MaxValueValidator(100)]
                    ),
                ),
                ("access_code", models.CharField(editable=False, max_length=8, unique=True)),
                ("password", models.CharField(blank=True, max_length=128)),
                ("results_released", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "assigned_students",
                    models.ManyToManyField(
                        blank=True,
                        limit_choices_to={"role": "student"},
                        related_name="assigned_exams",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="exams_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "test",
                "verbose_name_plural": "tests",
                "ordering": ["-opens_at"],
            },
        ),
        migrations.CreateModel(
            name="ExamProblem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("order", models.PositiveIntegerField(default=0)),
                (
                    "exam",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="exam_problems",
                        to="problems.exam",
                    ),
                ),
                (
                    "problem",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="exam_entries",
                        to="problems.problem",
                    ),
                ),
            ],
            options={
                "ordering": ["order", "id"],
                "constraints": [
                    models.UniqueConstraint(fields=("exam", "problem"), name="unique_problem_per_exam"),
                ],
            },
        ),
        migrations.AddField(
            model_name="exam",
            name="problems",
            field=models.ManyToManyField(related_name="exams", through="problems.ExamProblem", to="problems.problem"),
        ),
        migrations.CreateModel(
            name="ReferenceSolution",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "language",
                    models.CharField(
                        choices=[("python", "Python 3"), ("cpp", "C++"), ("java", "Java")],
                        max_length=10,
                    ),
                ),
                ("code", models.TextField()),
                (
                    "problem",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="reference_solution",
                        to="problems.problem",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="StarterCode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "language",
                    models.CharField(
                        choices=[("python", "Python 3"), ("cpp", "C++"), ("java", "Java")],
                        max_length=10,
                    ),
                ),
                ("code", models.TextField()),
                (
                    "problem",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="starter_codes",
                        to="problems.problem",
                    ),
                ),
            ],
            options={
                "ordering": ["language"],
                "constraints": [
                    models.UniqueConstraint(fields=("problem", "language"), name="unique_starter_code_per_language"),
                ],
            },
        ),
        migrations.CreateModel(
            name="TestCase",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("input_data", models.TextField(blank=True)),
                ("expected_output", models.TextField(blank=True)),
                ("is_hidden", models.BooleanField(default=True)),
                (
                    "weight",
                    models.PositiveIntegerField(
                        default=1,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(1000),
                        ],
                    ),
                ),
                ("order", models.PositiveIntegerField(default=0)),
                (
                    "problem",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="test_cases",
                        to="problems.problem",
                    ),
                ),
            ],
            options={
                "ordering": ["order", "id"],
            },
        ),
    ]

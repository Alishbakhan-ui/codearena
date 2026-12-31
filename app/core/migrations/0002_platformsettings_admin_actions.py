"""Admin task: PlatformSettings and the admin tools' audit actions."""
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import core.models
import problems.constants


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="auditlog",
            name="action",
            field=models.CharField(
                choices=[
                    ("results_released", "Results released"),
                    ("results_hidden", "Results hidden"),
                    ("score_overridden", "Score overridden"),
                    ("override_removed", "Override removed"),
                    ("rejudge_one", "Rejudge (one submission)"),
                    ("rejudge_problem", "Rejudge (all submissions of a problem)"),
                    ("flag_cleared", "Flag cleared"),
                    ("flag_kept", "Flag kept"),
                    ("standings_switched", "Standings switched"),
                    ("ai_feedback_switched", "AI feedback switched"),
                    ("students_imported", "Students imported"),
                    ("settings_changed", "Platform settings changed"),
                    ("rejudge_admin", "Rejudge (admin)"),
                    ("requeue_stuck_admin", "Requeue stuck submissions (admin)"),
                ],
                max_length=40,
            ),
        ),
        migrations.CreateModel(
            name="PlatformSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("enabled_languages", models.JSONField(default=problems.constants.default_allowed_languages)),
                (
                    "default_time_limit_ms",
                    models.PositiveIntegerField(
                        default=2000,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(10000),
                        ],
                    ),
                ),
                (
                    "default_memory_limit_mb",
                    models.PositiveIntegerField(
                        default=256,
                        validators=[
                            django.core.validators.MinValueValidator(32),
                            django.core.validators.MaxValueValidator(1024),
                        ],
                    ),
                ),
                (
                    "default_max_submissions",
                    models.PositiveIntegerField(
                        default=10,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(100),
                        ],
                    ),
                ),
                ("ai_judge_enabled", models.BooleanField(default=False)),
                ("ai_feedback_to_students_default", models.BooleanField(default=False)),
                (
                    "run_rate_limit_per_minute",
                    models.PositiveIntegerField(
                        default=core.models.default_run_rate_limit_per_minute,
                        validators=[django.core.validators.MaxValueValidator(1000)],
                    ),
                ),
                (
                    "run_rate_limit_per_hour",
                    models.PositiveIntegerField(
                        default=core.models.default_run_rate_limit_per_hour,
                        validators=[django.core.validators.MaxValueValidator(10000)],
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "updated_by",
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
                "verbose_name": "platform settings",
                "verbose_name_plural": "platform settings",
            },
        ),
    ]

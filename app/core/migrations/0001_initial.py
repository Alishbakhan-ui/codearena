"""Task 5B: AuditLog."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AuditLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "action",
                    models.CharField(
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
                        ],
                        max_length=40,
                    ),
                ),
                ("target_type", models.CharField(max_length=60)),
                ("target_id", models.PositiveBigIntegerField(blank=True, null=True)),
                ("details", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="audit_entries",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "audit log entry",
                "verbose_name_plural": "audit log",
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]

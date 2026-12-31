"""
Task 5C-2: accepting the integrity notice, the server auto-submit marker,
integrity event types (existing rows stay tab switches), and ExamNotice
(who got the "test assigned" / "reminder" email).
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("attempts", "0002_teacher_review_and_score_override"),
        ("problems", "0004_exam_show_standings_show_ai_feedback"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="examattempt",
            name="accepted_rules_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="examattempt",
            name="auto_submitted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="tabswitchevent",
            name="kind",
            field=models.CharField(
                blank=True,
                choices=[("hidden", "Page hidden"), ("blur", "Window lost focus")],
                default="hidden",
                max_length=10,
            ),
        ),
        # The default fills every existing row with "tab_switch".
        migrations.AddField(
            model_name="tabswitchevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("tab_switch", "Tab switch"),
                    ("paste_attempt", "Paste attempt"),
                    ("fullscreen_exit", "Left fullscreen"),
                ],
                default="tab_switch",
                max_length=20,
            ),
        ),
        migrations.CreateModel(
            name="ExamNotice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "kind",
                    models.CharField(choices=[("assigned", "Test assigned"), ("reminder", "Reminder")], max_length=10),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "exam",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="notices",
                        to="problems.exam",
                    ),
                ),
                (
                    "student",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="exam_notices",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at"],
                "constraints": [
                    models.UniqueConstraint(fields=("exam", "student", "kind"), name="one_exam_notice_per_kind"),
                ],
            },
        ),
    ]

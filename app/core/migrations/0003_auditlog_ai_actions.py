"""Task 6: audit actions of the AI judge (re-runs) and the AI test case helper."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_platformsettings_admin_actions"),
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
                    ("ai_review_rerun_one", "AI review re-run (one submission)"),
                    ("ai_review_rerun_problem", "AI review re-run (all submissions of a problem)"),
                    ("ai_test_cases_added", "AI test cases added"),
                ],
                max_length=40,
            ),
        ),
    ]

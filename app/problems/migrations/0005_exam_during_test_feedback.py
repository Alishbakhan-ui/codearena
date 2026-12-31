"""Exam.during_test_feedback (UI polish task): what students see of a Submit during the test. Default: full results."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("problems", "0004_exam_show_standings_show_ai_feedback"),
    ]

    operations = [
        migrations.AddField(
            model_name="exam",
            name="during_test_feedback",
            field=models.CharField(
                choices=[("full", "Full results"), ("verdict", "Verdict only"), ("submitted", 'Only "Submitted"')],
                default="full",
                max_length=10,
                verbose_name="During the test, students see",
            ),
        ),
    ]

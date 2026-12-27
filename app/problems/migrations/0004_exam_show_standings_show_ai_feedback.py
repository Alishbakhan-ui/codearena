"""Exam.show_standings and Exam.show_ai_feedback (task 5B). Both start off."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("problems", "0003_exam_is_published"),
    ]

    operations = [
        migrations.AddField(
            model_name="exam",
            name="show_standings",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="exam",
            name="show_ai_feedback",
            field=models.BooleanField(default=False),
        ),
    ]

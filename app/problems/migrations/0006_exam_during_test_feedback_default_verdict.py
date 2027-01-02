"""Safer default for NEW tests: "Verdict only" during the test. Existing tests keep their saved value (default change only)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("problems", "0005_exam_during_test_feedback"),
    ]

    operations = [
        migrations.AlterField(
            model_name="exam",
            name="during_test_feedback",
            field=models.CharField(
                choices=[("full", "Full results"), ("verdict", "Verdict only"), ("submitted", 'Only "Submitted"')],
                default="verdict",
                max_length=10,
                verbose_name="During the test, students see",
            ),
        ),
    ]

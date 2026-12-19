"""Exam.is_published: students can join only a published test. Existing tests start unpublished."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("problems", "0002_languages_python_c_cpp"),
    ]

    operations = [
        migrations.AddField(
            model_name="exam",
            name="is_published",
            field=models.BooleanField(default=False),
        ),
    ]

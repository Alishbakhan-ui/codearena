"""
Languages change from python/cpp/java to python/c/cpp.

Besides the new choices, this removes Java data that can no longer be used:
- Java starter code is deleted.
- A Java reference solution is deleted, and that problem's reference check
  is reset (the teacher must add a new reference solution).
- "java" is removed from every test's allowed languages (if nothing is left,
  all languages are allowed).
"""
from django.db import migrations, models

NEW_LANGUAGES = ["python", "c", "cpp"]


def remove_java(apps, schema_editor):
    StarterCode = apps.get_model("problems", "StarterCode")
    ReferenceSolution = apps.get_model("problems", "ReferenceSolution")
    Problem = apps.get_model("problems", "Problem")
    Exam = apps.get_model("problems", "Exam")

    StarterCode.objects.filter(language="java").delete()

    java_problem_ids = list(ReferenceSolution.objects.filter(language="java").values_list("problem_id", flat=True))
    ReferenceSolution.objects.filter(language="java").delete()
    Problem.objects.filter(pk__in=java_problem_ids).update(
        reference_check_status="not_checked",
        reference_check_report={"message": "The Java reference solution was removed. Add a new one."},
        reference_checked_at=None,
    )

    for exam in Exam.objects.all():
        languages = [language for language in exam.allowed_languages if language in NEW_LANGUAGES]
        if languages != exam.allowed_languages:
            exam.allowed_languages = languages or list(NEW_LANGUAGES)
            exam.save(update_fields=["allowed_languages"])


class Migration(migrations.Migration):

    dependencies = [
        ("problems", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="referencesolution",
            name="language",
            field=models.CharField(choices=[("python", "Python 3"), ("c", "C"), ("cpp", "C++")], max_length=10),
        ),
        migrations.AlterField(
            model_name="startercode",
            name="language",
            field=models.CharField(choices=[("python", "Python 3"), ("c", "C"), ("cpp", "C++")], max_length=10),
        ),
        migrations.RunPython(remove_java, migrations.RunPython.noop),
    ]

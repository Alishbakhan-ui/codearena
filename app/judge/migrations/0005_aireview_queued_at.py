"""AIReview.queued_at: when the review was last queued, so a stuck "pending" review can be re-run."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("judge", "0004_aireview_aitestcaserequest"),
    ]

    operations = [
        migrations.AddField(
            model_name="aireview",
            name="queued_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

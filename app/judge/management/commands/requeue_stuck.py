from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from judge.constants import STUCK_AFTER_MINUTES
from judge.models import Submission
from judge.runner import cleanup_leftover_sandboxes
from judge.services import queue_submission


class Command(BaseCommand):
    help = (
        "Put submissions that have been queued or running for too long "
        f"(default {STUCK_AFTER_MINUTES} minutes) back into the judging queue."
    )

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=STUCK_AFTER_MINUTES)

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(minutes=options["minutes"])
        stuck = Submission.objects.filter(
            Q(status=Submission.Status.QUEUED, created_at__lt=cutoff)
            | Q(status=Submission.Status.RUNNING, started_at__lt=cutoff)
        )
        ids = list(stuck.values_list("pk", flat=True))

        # Back to "queued" so the task may claim it again (see judge_submission).
        Submission.objects.filter(pk__in=ids).update(status=Submission.Status.QUEUED)
        for submission_id in ids:
            queue_submission(submission_id)

        self.stdout.write(self.style.SUCCESS(f"Re-queued {len(ids)} stuck submission(s)."))

        # Safety net: remove leftover sandbox containers / volumes (label
        # codearena=sandbox). Needs the Docker socket, so run this command in
        # the worker container; elsewhere it only logs a warning.
        containers, volumes = cleanup_leftover_sandboxes()
        self.stdout.write(
            self.style.SUCCESS(f"Removed {containers} leftover sandbox container(s) and {volumes} volume(s).")
        )

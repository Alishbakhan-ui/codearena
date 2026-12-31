from django.core.management.base import BaseCommand

from judge.constants import STUCK_AFTER_MINUTES
from judge.requeue import requeue_stuck
from judge.runner import cleanup_leftover_sandboxes


class Command(BaseCommand):
    help = (
        "Put submissions that have been queued or running for too long "
        f"(default {STUCK_AFTER_MINUTES} minutes) back into the judging queue."
    )

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=STUCK_AFTER_MINUTES)

    def handle(self, *args, **options):
        # The same rules as the admin's "Requeue stuck" button (judge/requeue.py).
        ids = requeue_stuck(minutes=options["minutes"])
        self.stdout.write(self.style.SUCCESS(f"Re-queued {len(ids)} stuck submission(s)."))

        # Safety net: remove leftover sandbox containers / volumes (label
        # codearena=sandbox). Needs the Docker socket, so run this command in
        # the worker container; elsewhere it only logs a warning.
        containers, volumes = cleanup_leftover_sandboxes()
        self.stdout.write(
            self.style.SUCCESS(f"Removed {containers} leftover sandbox container(s) and {volumes} volume(s).")
        )

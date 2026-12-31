from collections import Counter

from django.core.management.base import BaseCommand

from attempts.autosubmit import expired_attempt_ids, run_autosubmit


class Command(BaseCommand):
    help = (
        "Auto-submit the last saved code of attempts whose time ran out but that were never "
        "auto-submitted (worker down, task lost). Safe to run any number of times. Run it in the "
        "worker container; the worker also runs it once when it starts."
    )

    def handle(self, *args, **options):
        statuses = Counter()
        submitted = 0
        for attempt_id in expired_attempt_ids():
            try:
                result = run_autosubmit(attempt_id)
            except Exception as error:  # One broken attempt must not stop the others.
                statuses["error"] += 1
                self.stderr.write(f"Attempt {attempt_id}: {error}")
                continue
            statuses[result.status] += 1
            submitted += len(result.submissions)
        summary = ", ".join(f"{count} {status}" for status, count in sorted(statuses.items())) or "nothing to do"
        self.stdout.write(self.style.SUCCESS(f"Auto-submit: {submitted} submission(s) created ({summary})."))

"""Creating submissions (called from web views; the judging happens in tasks.py)."""
import logging

from django.contrib.auth import get_user_model
from django.db import transaction

from problems.constants import Language

from .models import Submission
from .tasks import judge_submission

logger = logging.getLogger(__name__)

IN_PROGRESS = [Submission.Status.QUEUED, Submission.Status.RUNNING]


class SubmissionRefused(Exception):
    """The submission was not accepted. The message is shown to the user."""


def create_submission(user, problem, language, code, kind, custom_input="", exam=None):
    """
    Save a new submission and put it in the judging queue.
    Only one submission per user per problem may be queued or running.
    """
    if language not in Language.values:
        raise SubmissionRefused("Unknown language.")
    if kind not in Submission.Kind.values:
        raise SubmissionRefused("Unknown submission type.")

    with transaction.atomic():
        # Lock this user's row until the transaction ends, so two requests sent
        # at the same moment cannot both pass the check below.
        get_user_model().objects.select_for_update().get(pk=user.pk)

        if Submission.objects.filter(user=user, problem=problem, status__in=IN_PROGRESS).exists():
            raise SubmissionRefused(
                "You already have a submission for this problem that is still being judged. "
                "Wait until it has finished, then try again."
            )

        submission = Submission.objects.create(
            user=user,
            problem=problem,
            exam=exam,
            language=language,
            code=code,
            kind=kind,
            custom_input=custom_input if kind == Submission.Kind.RUN else "",
        )
        # Queue it only after the transaction is saved, so the worker can find it.
        transaction.on_commit(lambda: queue_submission(submission.pk))
    return submission


def queue_submission(submission_id):
    """Never raises: if the queue is down, "requeue_stuck" picks the submission up later."""
    try:
        judge_submission.delay(submission_id)
    except Exception:
        logger.exception("Could not queue submission %s. Run requeue_stuck later.", submission_id)

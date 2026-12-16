import logging

from django.template.loader import render_to_string

from .models import EmailLog
from .tasks import send_email_task

logger = logging.getLogger(__name__)


def queue_email(to_email, subject, template_name, context, email_type):
    """
    Render a text email template and hand it to the Celery worker.

    This never raises: if the queue (Redis) is down, the failure is logged
    and the user's action (registering, creating a user, ...) still succeeds.
    """
    body = render_to_string(template_name, context)
    try:
        send_email_task.delay(to_email, subject, body, email_type)
    except Exception as exc:
        logger.exception("Could not queue %s email to %s", email_type, to_email)
        EmailLog.objects.create(
            to_email=to_email,
            subject=subject,
            email_type=email_type,
            status=EmailLog.Status.FAILED,
            error_message=f"Could not queue the email: {exc}",
        )

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from .models import EmailLog


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_email_task(self, to_email, subject, body, email_type):
    """
    Send one plain-text email. Runs in the Celery worker, never in the
    web request. Retries up to 3 times (30 seconds apart) and logs every
    attempt in EmailLog.
    """
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to_email])
    except Exception as exc:
        EmailLog.objects.create(
            to_email=to_email,
            subject=subject,
            email_type=email_type,
            status=EmailLog.Status.FAILED,
            error_message=f"Attempt {self.request.retries + 1}: {exc}",
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        return "failed"

    EmailLog.objects.create(
        to_email=to_email,
        subject=subject,
        email_type=email_type,
        status=EmailLog.Status.SENT,
    )
    return "sent"

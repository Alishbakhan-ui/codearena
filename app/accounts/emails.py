"""Building and queueing the account emails (verification and welcome)."""
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from notifications.emails import queue_email
from notifications.models import EmailLog

VERIFY_EMAIL_SALT = "accounts.verify-email"
VERIFY_EMAIL_MAX_AGE = 60 * 60 * 24  # Verification links expire after 24 hours.


def make_verification_token(user):
    # A signed, timestamped value. It cannot be changed without SECRET_KEY,
    # and we check its age when the link is clicked.
    return signing.dumps({"user_id": user.pk}, salt=VERIFY_EMAIL_SALT)


def read_verification_token(token):
    """Return the user id, or raise signing.SignatureExpired / signing.BadSignature."""
    data = signing.loads(token, salt=VERIFY_EMAIL_SALT, max_age=VERIFY_EMAIL_MAX_AGE)
    return data["user_id"]


def send_verification_email(user):
    link = settings.SITE_URL + reverse("verify_email", args=[make_verification_token(user)])
    queue_email(
        to_email=user.email,
        subject="Verify your CodeArena email address",
        template_name="emails/verification.txt",
        context={"user": user, "link": link},
        email_type=EmailLog.Type.VERIFICATION,
    )


def send_welcome_email(user):
    """Invitation for a user created by an admin: a link to set their password."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    link = settings.SITE_URL + reverse("password_reset_confirm", kwargs={"uidb64": uid, "token": token})
    queue_email(
        to_email=user.email,
        subject="Welcome to CodeArena – set your password",
        template_name="emails/welcome.txt",
        context={"user": user, "link": link},
        email_type=EmailLog.Type.WELCOME,
    )

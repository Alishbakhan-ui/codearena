from django.conf import settings
from django.contrib.auth import authenticate, login
from django.contrib.auth import views as auth_views
from django.core import signing
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme

from . import lockout
from .emails import read_verification_token, send_verification_email
from .forms import LoginForm, QueuedPasswordResetForm, RegisterForm, StyledSetPasswordForm
from .models import User
from .permissions import home_url_for


def home(request):
    """The site root: send people to their dashboard, or to the login page."""
    if request.user.is_authenticated:
        return redirect(home_url_for(request.user))
    return redirect("login")


def _safe_next_url(request):
    """The ?next= address, but only if it points to this site."""
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return next_url
    return None


def _login_page(request, admin_only):
    """Shared logic for /login (teachers, students) and /admin-login (admins)."""
    template = "accounts/admin_login.html" if admin_only else "accounts/login.html"

    if request.user.is_authenticated:
        return redirect(home_url_for(request.user))

    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        password = form.cleaned_data["password"]
        ip = lockout.get_client_ip(request)

        if lockout.is_locked(email, ip):
            form.add_error(None, "Too many failed login attempts. Please try again in 15 minutes.")
        else:
            # authenticate() returns None for a wrong password, an unknown
            # email, or a deactivated account (is_active=False).
            user = authenticate(request, email=email, password=password)

            if user is None:
                if lockout.record_failure(email, ip):
                    form.add_error(None, "Too many failed login attempts. Please try again in 15 minutes.")
                else:
                    form.add_error(None, "Invalid email or password.")
            elif admin_only and user.role != User.Role.ADMIN:
                form.add_error(
                    None,
                    "This login page is for administrators only. "
                    "Teachers and students, please use the normal login page.",
                )
            elif not admin_only and user.role == User.Role.ADMIN:
                form.add_error(None, "Administrators must sign in on the admin login page.")
            elif not user.is_email_verified:
                # Send a fresh link, at most once every 10 minutes per user.
                if cache.add(f"verification-resent:{user.pk}", True, timeout=10 * 60):
                    send_verification_email(user)
                form.add_error(
                    None,
                    "Please verify your email address first. We have sent you a "
                    "verification link (check your inbox).",
                )
            else:
                lockout.clear_failures(email)
                login(request, user)
                return redirect(_safe_next_url(request) or home_url_for(user))

    return render(request, template, {"form": form, "next": _safe_next_url(request) or ""})


def login_view(request):
    return _login_page(request, admin_only=False)


def admin_login_view(request):
    return _login_page(request, admin_only=True)


def register(request):
    """Student self-registration. The account can't log in until the email is verified."""
    if request.user.is_authenticated:
        return redirect(home_url_for(request.user))

    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.role = User.Role.STUDENT
        user.is_email_verified = False
        user.save()
        send_verification_email(user)
        return redirect("check_email")

    return render(request, "accounts/register.html", {"form": form})


def check_email(request):
    return render(request, "accounts/check_email.html")


def verify_email(request, token):
    try:
        user_id = read_verification_token(token)
    except signing.SignatureExpired:
        return render(request, "accounts/verify_result.html", {"status": "expired"})
    except signing.BadSignature:
        return render(request, "accounts/verify_result.html", {"status": "invalid"})

    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return render(request, "accounts/verify_result.html", {"status": "invalid"})

    if not user.is_email_verified:
        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])
    return render(request, "accounts/verify_result.html", {"status": "ok"})


class LogoutView(auth_views.LogoutView):
    """Logout only accepts POST (a form with a CSRF token), never a plain link."""

    next_page = reverse_lazy("login")


# --- Password reset (Django's built-in views with our templates) -------------

class PasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    form_class = QueuedPasswordResetForm
    # Build the link in the email from SITE_URL, not from the request's
    # Host header (which a client could fake).
    extra_email_context = {"site_url": settings.SITE_URL}


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    """
    The "choose a new password" page. Used by both password reset emails and
    the welcome/invitation email. A valid link proves the person owns the
    email address, so we also mark the email as verified.
    """

    template_name = "accounts/password_reset_confirm.html"
    form_class = StyledSetPasswordForm

    def dispatch(self, *args, **kwargs):
        response = super().dispatch(*args, **kwargs)
        if self.validlink and not self.user.is_email_verified:
            self.user.is_email_verified = True
            self.user.save(update_fields=["is_email_verified"])
        return response


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"

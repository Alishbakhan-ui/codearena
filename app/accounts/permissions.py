from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import reverse

# Where each role goes after logging in.
ROLE_HOME_URL_NAMES = {
    "admin": "manage_home",
    "teacher": "teacher_home",
    "student": "student_home",
}


def home_url_for(user):
    return reverse(ROLE_HOME_URL_NAMES[user.role])


def role_required(*roles):
    """
    Allow a view only for logged-in users with one of the given roles.

        @role_required("admin")
        def my_view(request): ...

    - Not logged in -> redirect to the login page (admin pages use /admin-login).
    - Logged in with the wrong role -> HTTP 403 Forbidden.
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                login_url = reverse("admin_login") if roles == ("admin",) else reverse("login")
                return redirect_to_login(request.get_full_path(), login_url=login_url)
            if request.user.role not in roles:
                raise PermissionDenied
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator

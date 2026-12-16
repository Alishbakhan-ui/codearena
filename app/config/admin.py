from django.contrib import admin
from django.contrib.auth.views import redirect_to_login
from django.urls import reverse


class CodeArenaAdminSite(admin.AdminSite):
    """
    Django's built-in admin (/django-admin/), restricted to users with
    role=admin AND is_staff.
    """

    site_header = "CodeArena – Django admin"
    site_title = "CodeArena admin"

    def has_permission(self, request):
        user = request.user
        return user.is_active and user.is_staff and getattr(user, "role", None) == "admin"

    def login(self, request, extra_context=None):
        # Send everyone to our own /admin-login page, which has the
        # failed-attempt lockout. Django's admin login page does not.
        next_url = request.GET.get("next") or reverse("admin:index")
        return redirect_to_login(next_url, login_url=reverse("admin_login"))

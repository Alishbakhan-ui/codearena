from django.contrib import admin
from django.urls import include, path

from core.views import health

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("health", health, name="health"),
    path("", include("accounts.urls")),
    path("", include("dashboard.urls")),
    path("", include("problems.urls")),
    path("", include("judge.urls")),
    path("", include("attempts.urls")),
]

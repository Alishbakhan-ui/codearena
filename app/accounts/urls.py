from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("login", views.login_view, name="login"),
    path("admin-login", views.admin_login_view, name="admin_login"),
    path("logout", views.LogoutView.as_view(), name="logout"),
    path("register", views.register, name="register"),
    path("register/check-email", views.check_email, name="check_email"),
    path("verify-email/<str:token>", views.verify_email, name="verify_email"),
    # Password reset. These URL names are the ones Django's views expect.
    path("password-reset", views.PasswordResetView.as_view(), name="password_reset"),
    path("password-reset/sent", views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path(
        "password-reset/<uidb64>/<token>",
        views.PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("password-reset/complete", views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
]

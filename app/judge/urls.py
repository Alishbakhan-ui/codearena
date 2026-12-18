from django.urls import path

from . import views

urlpatterns = [
    path("teacher/problems/<int:pk>/try/", views.try_code, name="try_code"),
    path("teacher/submissions/<int:pk>/", views.teacher_submission_detail, name="teacher_submission_detail"),
]

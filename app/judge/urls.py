from django.urls import path

from . import views

urlpatterns = [
    path("teacher/problems/<int:pk>/try/", views.try_code, name="try_code"),
    path("teacher/submissions/<int:pk>/", views.teacher_submission_detail, name="teacher_submission_detail"),
    path("teacher/submissions/<int:pk>/rejudge/", views.teacher_submission_rejudge, name="teacher_submission_rejudge"),
    path("teacher/submissions/<int:pk>/feedback/", views.teacher_submission_feedback,
         name="teacher_submission_feedback"),
    path("teacher/submissions/<int:pk>/ai-review/", views.teacher_submission_ai_rerun,
         name="teacher_submission_ai_rerun"),
]

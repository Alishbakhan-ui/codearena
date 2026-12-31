from django.urls import path

from . import admin_views, views

urlpatterns = [
    path("teacher/", views.teacher_home, name="teacher_home"),
    path("student/", views.student_home, name="student_home"),
    path("manage/", views.manage_home, name="manage_home"),
    path("manage/users/", views.user_list, name="user_list"),
    path("manage/users/new/", views.user_create, name="user_create"),
    path("manage/users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("manage/users/<int:pk>/toggle-active/", views.user_toggle_active, name="user_toggle_active"),
    path("manage/users/<int:pk>/delete/", views.user_delete, name="user_delete"),
    # Admin tools (dashboard/admin_views.py).
    path("manage/users/import/", admin_views.user_import, name="user_import"),
    path("manage/users/import/confirm/", admin_views.user_import_confirm, name="user_import_confirm"),
    path("manage/users/import/result/", admin_views.user_import_result, name="user_import_result"),
    path("manage/users/import/template.csv", admin_views.user_import_template, name="user_import_template"),
    path("manage/settings/", admin_views.platform_settings, name="manage_settings"),
    path("manage/audit/", admin_views.audit_log, name="manage_audit"),
    path("manage/audit/csv/", admin_views.audit_log_csv, name="manage_audit_csv"),
    path("manage/submissions/", admin_views.submissions_admin, name="manage_submissions"),
    path("manage/submissions/<int:pk>/rejudge/", admin_views.submission_rejudge_admin,
         name="manage_submission_rejudge"),
    path("manage/submissions/rejudge-all/", admin_views.submissions_rejudge_all, name="manage_submissions_rejudge_all"),
    path("manage/submissions/requeue-stuck/", admin_views.submissions_requeue_stuck,
         name="manage_submissions_requeue"),
]

from django.urls import path

from . import views

urlpatterns = [
    path("teacher/", views.teacher_home, name="teacher_home"),
    path("student/", views.student_home, name="student_home"),
    path("manage/", views.manage_home, name="manage_home"),
    path("manage/users/", views.user_list, name="user_list"),
    path("manage/users/new/", views.user_create, name="user_create"),
    path("manage/users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("manage/users/<int:pk>/toggle-active/", views.user_toggle_active, name="user_toggle_active"),
    path("manage/users/<int:pk>/delete/", views.user_delete, name="user_delete"),
]

from django.urls import path

from . import views

urlpatterns = [
    path("student/join/", views.join, name="student_join"),
    path("student/tests/", views.my_tests, name="student_tests"),
    path("student/tests/<int:exam_pk>/", views.test_page, name="student_test"),
    path("student/tests/<int:exam_pk>/start/", views.start, name="student_test_start"),
    path("student/tests/<int:exam_pk>/finish/", views.finish, name="student_test_finish"),
    path("student/tests/<int:exam_pk>/tab-switch/", views.tab_switch, name="student_test_tab_switch"),
    path("student/tests/<int:exam_pk>/problems/<int:problem_pk>/", views.solve, name="student_solve"),
    path("student/tests/<int:exam_pk>/problems/<int:problem_pk>/submit/", views.submit, name="student_solve_submit"),
    path("student/tests/<int:exam_pk>/problems/<int:problem_pk>/draft/", views.draft_save,
         name="student_solve_draft"),
    path("student/submissions/<int:pk>/", views.submission_page, name="student_submission"),
    path("student/submissions/<int:pk>/status/", views.submission_status, name="student_submission_status"),
]

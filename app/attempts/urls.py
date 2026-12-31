from django.urls import path

from . import teacher_views, views

urlpatterns = [
    # Teacher: results of a test (names start with "exam_", so the sidebar shows "Tests").
    path("teacher/tests/<int:pk>/results/", teacher_views.exam_results_page, name="exam_results"),
    path("teacher/tests/<int:pk>/results/csv/", teacher_views.exam_results_csv, name="exam_results_csv"),
    path("teacher/tests/<int:pk>/results/release/", teacher_views.exam_results_release, name="exam_results_release"),
    path("teacher/tests/<int:pk>/results/settings/", teacher_views.exam_results_settings,
         name="exam_results_settings"),
    path("teacher/tests/<int:pk>/results/problems/<int:problem_pk>/rejudge/", teacher_views.exam_rejudge_problem,
         name="exam_rejudge_problem"),
    path("teacher/tests/<int:pk>/results/problems/<int:problem_pk>/ai-review/", teacher_views.exam_ai_rerun_problem,
         name="exam_ai_rerun_problem"),
    path("teacher/tests/<int:pk>/attempts/<int:attempt_pk>/", teacher_views.exam_attempt_detail,
         name="exam_attempt_detail"),
    path("teacher/tests/<int:pk>/attempts/<int:attempt_pk>/comment/", teacher_views.exam_attempt_comment,
         name="exam_attempt_comment"),
    path("teacher/tests/<int:pk>/attempts/<int:attempt_pk>/flag/", teacher_views.exam_attempt_flag,
         name="exam_attempt_flag"),
    path("teacher/tests/<int:pk>/attempts/<int:attempt_pk>/problems/<int:problem_pk>/override/",
         teacher_views.exam_score_override, name="exam_score_override"),
    path("teacher/tests/<int:pk>/attempts/<int:attempt_pk>/problems/<int:problem_pk>/override/remove/",
         teacher_views.exam_score_override_remove, name="exam_score_override_remove"),
    # Student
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
    path("student/tests/<int:exam_pk>/problems/<int:problem_pk>/final-submit/", views.final_submit_view,
         name="student_solve_final_submit"),
    path("student/submissions/<int:pk>/", views.submission_page, name="student_submission"),
    path("student/submissions/<int:pk>/status/", views.submission_status, name="student_submission_status"),
]

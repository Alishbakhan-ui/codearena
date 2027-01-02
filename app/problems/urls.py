from django.urls import path

from . import ai_views, exam_views, views

urlpatterns = [
    # Question bank
    path("teacher/problems/", views.problem_list, name="problem_list"),
    path("teacher/problems/new/", views.problem_create, name="problem_create"),
    path("teacher/problems/<int:pk>/", views.problem_detail, name="problem_detail"),
    path("teacher/problems/<int:pk>/edit/", views.problem_edit, name="problem_edit"),
    path("teacher/problems/<int:pk>/status.json", views.problem_status, name="problem_status"),
    path("teacher/problems/<int:pk>/publish/", views.problem_publish, name="problem_publish"),
    path("teacher/problems/<int:pk>/archive/", views.problem_archive, name="problem_archive"),
    path("teacher/problems/<int:pk>/reference-check/", views.problem_reference_check,
         name="problem_reference_check"),
    path("teacher/problems/<int:pk>/starter-code/", views.starter_code_save, name="starter_code_save"),
    path("teacher/problems/<int:pk>/reference-solution/", views.reference_solution_save,
         name="reference_solution_save"),
    # Test cases of a problem
    path("teacher/problems/<int:pk>/cases/new/", views.test_case_create, name="test_case_create"),
    path("teacher/problems/<int:pk>/cases/upload/", views.test_case_upload, name="test_case_upload"),
    path("teacher/problems/<int:pk>/cases/<int:case_pk>/edit/", views.test_case_edit, name="test_case_edit"),
    path("teacher/problems/<int:pk>/cases/<int:case_pk>/delete/", views.test_case_delete,
         name="test_case_delete"),
    # AI test case helper (Task 6)
    path("teacher/problems/<int:pk>/cases/ai/", ai_views.problem_ai_test_cases, name="problem_ai_test_cases"),
    path("teacher/problems/<int:pk>/cases/ai/<int:request_pk>/add/", ai_views.problem_ai_test_cases_add,
         name="problem_ai_test_cases_add"),
    # Tests (Exams)
    path("teacher/tests/", exam_views.exam_list, name="exam_list"),
    path("teacher/tests/new/", exam_views.exam_create, name="exam_create"),
    path("teacher/tests/<int:pk>/", exam_views.exam_detail, name="exam_detail"),
    path("teacher/tests/<int:pk>/edit/", exam_views.exam_edit, name="exam_edit"),
    path("teacher/tests/<int:pk>/publish/", exam_views.exam_publish, name="exam_publish"),
    path("teacher/tests/<int:pk>/regenerate-code/", exam_views.exam_regenerate_code,
         name="exam_regenerate_code"),
]

"""
Teacher pages for Exams, shown in the UI as "Tests" (/teacher/tests/).

Teachers see and edit only the tests they created; admins see and edit all.
(A test's detail page shows its access code, so other teachers must not see it.)
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from attempts.notices import notify_assigned, schedule_reminder
from core.platform import ai_feedback_default, exam_form_defaults

from .forms import ExamForm
from .models import Exam
from .views import teacher_or_admin


def get_own_exam(request, pk):
    """The test, or HTTP 403 if this user did not create it (admins may open all)."""
    exam = get_object_or_404(Exam, pk=pk)
    if not exam.can_edit(request.user):
        raise PermissionDenied
    return exam


@teacher_or_admin
def exam_list(request):
    exams = Exam.objects.select_related("created_by").annotate(
        problem_count=Count("exam_problems", distinct=True),
        student_count=Count("assigned_students", distinct=True),
    )
    if request.user.role != User.Role.ADMIN:
        exams = exams.filter(created_by=request.user)
    return render(request, "problems/exam_list.html", {"exams": exams})


@teacher_or_admin
def exam_create(request):
    # A new test starts with the admin's defaults (/manage/settings/).
    form = ExamForm(request.POST or None, initial=exam_form_defaults())
    if request.method == "POST" and form.is_valid():
        form.instance.created_by = request.user
        form.instance.show_ai_feedback = ai_feedback_default()
        with transaction.atomic():  # The test, its problems and students are saved together, or not at all.
            exam = form.save()
        messages.success(request, f'Created the test "{exam.title}".')
        return redirect("exam_detail", pk=exam.pk)
    return render(request, "problems/exam_form.html", {"form": form, "title": "New test"})


def _assigned_message(count):
    return f" {count} \"test assigned\" email{'s' if count != 1 else ''} queued." if count else ""


@teacher_or_admin
def exam_edit(request, pk):
    exam = get_own_exam(request, pk)
    title = f"Edit test: {exam.title}"
    old_opens_at = exam.opens_at
    old_student_ids = set(exam.assigned_students.values_list("pk", flat=True))
    form = ExamForm(request.POST or None, instance=exam)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            exam = form.save()
        # A published test: email ONLY the students this edit added (each student only
        # ever once), and schedule a new reminder if the opening time moved.
        # Never raises; a failed email does not stop the save.
        added = exam.assigned_students.exclude(pk__in=old_student_ids).values_list("pk", flat=True)
        emailed = notify_assigned(exam, students=list(added))
        if exam.is_published and exam.opens_at != old_opens_at:
            schedule_reminder(exam)
        messages.success(request, "Test saved." + _assigned_message(emailed))
        return redirect("exam_detail", pk=exam.pk)
    return render(request, "problems/exam_form.html", {"form": form, "title": title, "exam": exam})


@teacher_or_admin
def exam_detail(request, pk):
    exam = get_own_exam(request, pk)
    context = {
        "exam": exam,
        "exam_problems": exam.exam_problems.select_related("problem"),
        "students": exam.assigned_students.order_by("last_name", "first_name", "email"),
    }
    return render(request, "problems/exam_detail.html", context)


@teacher_or_admin
@require_POST
def exam_publish(request, pk):
    """Publish (students can join with the access code) or unpublish the test."""
    exam = get_own_exam(request, pk)
    if request.POST.get("action") == "unpublish":
        exam.is_published = False
        exam.save(update_fields=["is_published"])
        messages.success(request, "Test unpublished. Students can no longer join, start or work on it.")
    elif not exam.exam_problems.exists():
        messages.error(request, "Add at least one problem before publishing this test.")
    else:
        exam.is_published = True
        exam.save(update_fields=["is_published"])
        # Emails (attempts/notices.py): "test assigned" to every assigned student
        # not emailed before, and a reminder 1 hour before it opens. Never raise.
        emailed = notify_assigned(exam)
        schedule_reminder(exam)
        messages.success(
            request,
            f"Test published. Students can join it with the access code {exam.access_code}." + _assigned_message(emailed),
        )
    return redirect("exam_detail", pk=exam.pk)


@teacher_or_admin
@require_POST
def exam_regenerate_code(request, pk):
    exam = get_own_exam(request, pk)
    exam.regenerate_access_code()
    messages.success(request, f"New access code: {exam.access_code}. The old code no longer works.")
    return redirect("exam_detail", pk=exam.pk)

from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.emails import send_welcome_email
from accounts.models import User
from accounts.permissions import role_required
from attempts.models import ExamAttempt
from attempts.grading import attempt_result
from judge.constants import Verdict
from judge.models import Submission
from notifications.models import EmailLog
from problems.models import Exam, Problem, TestCase

from .admin_views import internal_errors_last_day
from .forms import UserCreateForm, UserEditForm
from .queue_status import get_queue_status


# --- Teacher dashboard ---------------------------------------------------------
# Read-only numbers for the teacher's own problems, tests and submissions.

PROBLEM_FILTERS = [
    ("all", "All"),
    ("published", "Published"),
    ("draft", "Draft"),
    ("attention", "Needs attention"),
]


def _attention_reasons(problem):
    """Why a (non-archived) problem is not ready yet. Empty list = ready."""
    if problem.status == Problem.Status.ARCHIVED:
        return []
    reasons = []
    if problem.hidden_count == 0:
        reasons.append("No hidden test case")
    if problem.reference_check_status != Problem.ReferenceCheckStatus.PASSED:
        reasons.append("Reference check not passed")
    return reasons


@role_required(User.Role.TEACHER)
def teacher_home(request):
    teacher = request.user
    problems = list(Problem.objects.filter(created_by=teacher))
    problem_ids = [problem.pk for problem in problems]

    # Hidden test cases per problem.
    hidden_counts = dict(
        TestCase.objects.filter(problem_id__in=problem_ids, is_hidden=True)
        .values_list("problem_id")
        .annotate(count=Count("id"))
    )
    # Distinct users who submitted ("Submit", all tests) / got Accepted, per problem.
    solve_counts = {
        row["problem_id"]: row
        for row in Submission.objects.filter(problem_id__in=problem_ids, kind=Submission.Kind.SUBMIT)
        .values("problem_id")
        .annotate(
            tried=Count("user", distinct=True),
            solved=Count("user", distinct=True, filter=Q(verdict=Verdict.ACCEPTED)),
        )
    }

    for problem in problems:
        problem.hidden_count = hidden_counts.get(problem.pk, 0)
        counts = solve_counts.get(problem.pk, {})
        problem.tried_count = counts.get("tried", 0)
        problem.solved_count = counts.get("solved", 0)
        problem.solved_percent = (
            round(100 * problem.solved_count / problem.tried_count) if problem.tried_count else 0
        )
        problem.attention_reasons = _attention_reasons(problem)
        # Open the tab that fixes the first problem: test cases before the reference check.
        problem.fix_section = "test-cases" if problem.hidden_count == 0 else "reference-solution"

    attention = [problem for problem in problems if problem.attention_reasons]
    filtered = {
        "all": problems,
        "published": [p for p in problems if p.status == Problem.Status.PUBLISHED],
        "draft": [p for p in problems if p.status == Problem.Status.DRAFT],
        "attention": attention,
    }
    selected = request.GET.get("show", "all")
    if selected not in filtered:
        selected = "all"

    # Stat cards.
    my_submissions = Submission.objects.filter(problem__created_by=teacher)
    start_of_today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    week = my_submissions.filter(created_at__gte=timezone.now() - timedelta(days=7)).exclude(verdict="")
    week_counts = week.aggregate(judged=Count("id"), accepted=Count("id", filter=Q(verdict=Verdict.ACCEPTED)))
    pass_rate = (
        round(100 * week_counts["accepted"] / week_counts["judged"]) if week_counts["judged"] else None
    )

    context = {
        "filters": [(key, label, len(filtered[key])) for key, label in PROBLEM_FILTERS],
        "selected_filter": selected,
        "problems": filtered[selected],
        "attention": attention,
        "stats": {
            "published": len(filtered["published"]),
            "draft": len(filtered["draft"]),
            "tests": Exam.objects.filter(created_by=teacher).count(),
            "submissions_today": my_submissions.filter(created_at__gte=start_of_today).count(),
            "pass_rate": pass_rate,
            "judged_week": week_counts["judged"],
        },
        "recent_submissions": my_submissions.select_related("user", "problem").prefetch_related("results")[:10],
    }
    return render(request, "dashboard/teacher_home.html", context)


# --- Student dashboard ----------------------------------------------------------

@role_required(User.Role.STUDENT)
def student_home(request):
    now = timezone.now()
    attempts = list(ExamAttempt.objects.filter(student=request.user).select_related("exam"))
    for attempt in attempts:
        attempt.current_state = attempt.state(now)

    # Joined, but not started yet (the test opens later, or it is open and waiting for "Start test").
    upcoming = sorted(
        (a for a in attempts if a.current_state in ("upcoming", "ready") and a.exam.is_published),
        key=lambda a: a.exam.opens_at,
    )
    running = sorted((a for a in attempts if a.current_state == "running"), key=lambda a: a.deadline)
    finished_all = sorted(
        (a for a in attempts if a.current_state == "finished"),
        key=lambda a: a.submitted_at or a.deadline,
        reverse=True,
    )
    finished = finished_all[:5]
    for attempt in finished:
        if attempt.exam.results_released:
            # Scores per problem, the total and the teacher's comment (attempts/grading.py).
            attempt.result = attempt_result(attempt)
            attempt.marks, attempt.out_of = attempt.result.total, attempt.result.out_of
            attempt.feedback_count = Submission.objects.filter(
                user_id=attempt.student_id, exam_id=attempt.exam_id
            ).exclude(teacher_feedback="").count()

    context = {
        "upcoming": upcoming,
        "active": running[0] if running else None,
        "more_running": running[1:],
        "finished": finished,
        "stats": {
            "joined": len(attempts),
            "upcoming": len(upcoming),
            "running": len(running),
            "finished": len(finished_all),
        },
        "server_now": now,
    }
    return render(request, "dashboard/student_home.html", context)


# --- Admin panel (/manage/) --------------------------------------------------

@role_required(User.Role.ADMIN)
def manage_home(request):
    context = {
        "user_counts": {
            "admins": User.objects.filter(role=User.Role.ADMIN).count(),
            "teachers": User.objects.filter(role=User.Role.TEACHER).count(),
            "students": User.objects.filter(role=User.Role.STUDENT).count(),
        },
        "queue": get_queue_status(),
        "email_logs": EmailLog.objects.all()[:10],
        "internal_errors_day": internal_errors_last_day(),
    }
    return render(request, "dashboard/manage_home.html", context)


@role_required(User.Role.ADMIN)
def user_list(request):
    users = User.objects.order_by("role", "email")

    role = request.GET.get("role", "")
    if role in User.Role.values:
        users = users.filter(role=role)

    active = request.GET.get("active", "")
    if active == "yes":
        users = users.filter(is_active=True)
    elif active == "no":
        users = users.filter(is_active=False)

    context = {"users": users, "roles": User.Role.choices, "selected_role": role, "selected_active": active}
    return render(request, "dashboard/user_list.html", context)


@role_required(User.Role.ADMIN)
def user_create(request):
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        send_welcome_email(user)
        messages.success(request, f"Created {user.email}. A welcome email has been queued.")
        return redirect("user_list")
    return render(request, "dashboard/user_form.html", {"form": form, "title": "Create user"})


@role_required(User.Role.ADMIN)
def user_edit(request, pk):
    user = get_object_or_404(User, pk=pk)
    title = f"Edit {user.email}"  # Before the form runs, which may change user.email.
    form = UserEditForm(request.POST or None, instance=user, editing_self=(user == request.user))
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Saved {user.email}.")
        return redirect("user_list")
    return render(request, "dashboard/user_form.html", {"form": form, "title": title})


@role_required(User.Role.ADMIN)
@require_POST
def user_toggle_active(request, pk):
    user = get_object_or_404(User, pk=pk)
    if user == request.user:
        messages.error(request, "You cannot deactivate your own account.")
        return redirect("user_list")

    user.is_active = not user.is_active
    user.save(update_fields=["is_active"])
    state = "reactivated" if user.is_active else "deactivated"
    messages.success(request, f"{user.email} has been {state}.")
    return redirect("user_list")


@role_required(User.Role.ADMIN)
def user_delete(request, pk):
    user = get_object_or_404(User, pk=pk)
    if user == request.user:
        messages.error(request, "You cannot delete your own account.")
        return redirect("user_list")

    if request.method == "POST":
        email = user.email
        user.delete()
        messages.success(request, f"Deleted {email}.")
        return redirect("user_list")

    return render(request, "dashboard/user_confirm_delete.html", {"target": user})

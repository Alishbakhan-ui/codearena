from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.emails import send_welcome_email
from accounts.models import User
from accounts.permissions import role_required
from notifications.models import EmailLog

from .forms import UserCreateForm, UserEditForm
from .queue_status import get_queue_status


# --- Teacher and student dashboards (placeholders for now) ------------------

@role_required(User.Role.TEACHER)
def teacher_home(request):
    return render(request, "dashboard/teacher_home.html")


@role_required(User.Role.STUDENT)
def student_home(request):
    return render(request, "dashboard/student_home.html")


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

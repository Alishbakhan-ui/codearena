"""
The admin's tools under /manage/ (admin role only, checked on the server):

    users/import/         CSV import of students: upload -> preview -> confirm -> result
    settings/             platform settings + a read-only "System" section
    audit/                the audit log (read only), filters, CSV download
    submissions/          Internal Errors and stuck submissions: rejudge, requeue

SECURITY
- Every view has role_required("admin"): others get 403, logged-out users
  go to the admin login. Every change is a POST with CSRF.
- The CSV preview is kept in the session; the confirm step only sends the
  preview's id, so a changed form cannot add rows.
- Every admin action writes ONE audit entry (core.audit.record), without secrets.
- No secret (API key, password) is ever put on a page: only "configured" or not.
"""
import csv
import json
import secrets
import time
from datetime import datetime, timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.models import User
from accounts.permissions import role_required
from attempts.notices import notify_assigned
from attempts.teacher_views import UTF8_BOM, _csv_safe
from core.audit import record
from core.models import AuditLog
from core.platform import clear_platform_settings_cache, load_platform_settings_for_edit
from judge.ai_judge.client import ai_status
from judge.constants import STUCK_AFTER_MINUTES, Verdict
from judge.models import Submission
from judge.rejudge import rejudge_submission
from judge.requeue import requeue_stuck, stuck_filter

from .admin_forms import AuditFilterForm, PlatformSettingsForm, StudentImportConfirmForm, StudentImportForm
from .queue_status import get_queue_status
from .student_import import (
    CREATE,
    ERROR,
    EXISTS,
    MAX_IMPORT_BYTES,
    ImportFileError,
    create_students,
    preview_rows,
    read_csv_rows,
)
from .system_status import get_system_status

admin_only = role_required(User.Role.ADMIN)


# --- 1. CSV import of students ------------------------------------------------------------

PREVIEW_SESSION_KEY = "admin_student_import"
RESULT_SESSION_KEY = "admin_student_import_result"
PREVIEW_MAX_AGE = 30 * 60  # Seconds; then the file must be uploaded again.
# A request bigger than this is refused before Django reads the upload
# (the 1 MB file plus room for the multipart headers and the CSRF token).
MAX_IMPORT_REQUEST_BYTES = MAX_IMPORT_BYTES + 64 * 1024
TEMPLATE_CSV = "name,email\r\n"


def _content_length(request):
    try:
        return int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return 0


def _counts(rows):
    return {
        "create": sum(1 for row in rows if row.status == CREATE),
        "exists": sum(1 for row in rows if row.status == EXISTS),
        "error": sum(1 for row in rows if row.status == ERROR),
    }


@admin_only
@csrf_exempt  # CSRF IS checked: by csrf_protect in _user_import, after the size check below.
def user_import(request):
    """Step 1: upload. A valid file shows the preview; nothing is saved."""
    if request.method == "POST" and _content_length(request) > MAX_IMPORT_REQUEST_BYTES:
        # Refused before the upload is read, so a huge file cannot fill the server's disk.
        # An empty (unbound) form plus the message: add_error() only works on a bound, cleaned form.
        context = {"form": StudentImportForm(), "upload_error": "The file is too large (at most 1 MB)."}
        return render(request, "dashboard/user_import.html", context, status=413)
    return _user_import(request)


@csrf_protect
@require_http_methods(["GET", "POST"])
def _user_import(request):
    form = StudentImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        uploaded = form.cleaned_data["csv_file"]
        try:
            raw_rows = read_csv_rows(uploaded.read(MAX_IMPORT_BYTES + 1))
        except ImportFileError as error:
            form.add_error("csv_file", str(error))
        else:
            rows = preview_rows(raw_rows)
            token = secrets.token_urlsafe(16)
            request.session[PREVIEW_SESSION_KEY] = {
                "token": token,
                "file_name": uploaded.name[:200],
                "rows": [[line, name, email] for line, name, email in raw_rows],
                "created": time.time(),
            }
            context = {
                "rows": rows,
                "counts": _counts(rows),
                "file_name": uploaded.name[:200],
                "confirm_form": StudentImportConfirmForm(initial={"token": token}),
            }
            return render(request, "dashboard/user_import_preview.html", context)
    return render(request, "dashboard/user_import.html", {"form": form})


def _saved_preview(request, token):
    """The preview kept in the session, if the token matches and it is not too old."""
    preview = request.session.get(PREVIEW_SESSION_KEY)
    if not preview or not token or not secrets.compare_digest(str(preview.get("token", "")), str(token)):
        return None
    if time.time() - float(preview.get("created", 0)) > PREVIEW_MAX_AGE:
        return None
    return preview


@admin_only
@require_POST
def user_import_confirm(request):
    """Step 2: create the valid new rows of the preview kept in the session (never rows from the form)."""
    form = StudentImportConfirmForm(request.POST)
    preview = _saved_preview(request, request.POST.get("token", ""))
    if preview is None:
        messages.error(request, "This preview has expired or was already imported. Upload the file again.")
        return redirect("user_import")
    if not form.is_valid():
        messages.error(request, "Choose a test from the list, or no test.")
        return redirect("user_import")
    del request.session[PREVIEW_SESSION_KEY]  # One import per preview.

    # Checked again now: someone may have registered since the preview.
    rows = preview_rows([tuple(row) for row in preview["rows"]])
    counts = _counts(rows)
    created, skipped_now = create_students(rows)

    exam = form.cleaned_data.get("exam")
    assigned_emails = 0
    if exam is not None and created:
        exam.assigned_students.add(*created)
        # Only the students this import assigned (never those already on the test);
        # published tests only; each student only once; never raises.
        assigned_emails = notify_assigned(exam, students=created)

    result = {
        "created": len(created),
        "skipped": counts["exists"] + skipped_now,
        "errors": counts["error"],
        "file_name": preview["file_name"],
        "exam_title": exam.title if exam else "",
        "assigned_emails": assigned_emails,
    }
    record(request.user, AuditLog.Action.STUDENTS_IMPORTED, exam, {
        "file_name": preview["file_name"],
        "created": result["created"],
        "skipped": result["skipped"],
        "errors": result["errors"],
        "exam_id": exam.pk if exam else None,
        "welcome_emails_queued": result["created"],
    })
    request.session[RESULT_SESSION_KEY] = result
    return redirect("user_import_result")


@admin_only
@require_GET
def user_import_result(request):
    result = request.session.get(RESULT_SESSION_KEY)
    if not result:
        return redirect("user_import")
    return render(request, "dashboard/user_import_result.html", {"result": result})


@admin_only
@require_GET
def user_import_template(request):
    response = HttpResponse(TEMPLATE_CSV, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="students-template.csv"'
    return response


# --- 2. Platform settings -----------------------------------------------------------------

SETTINGS_FIELDS = PlatformSettingsForm.Meta.fields


@admin_only
@require_http_methods(["GET", "POST"])
def platform_settings(request):
    current = load_platform_settings_for_edit()
    old = {name: getattr(current, name) for name in SETTINGS_FIELDS}
    form = PlatformSettingsForm(request.POST or None, instance=current)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        saved.updated_by = request.user
        saved.save()
        clear_platform_settings_cache()
        new = {name: getattr(saved, name) for name in SETTINGS_FIELDS}
        changes = {name: {"old": old[name], "new": new[name]} for name in SETTINGS_FIELDS if old[name] != new[name]}
        record(request.user, AuditLog.Action.SETTINGS_CHANGED, saved, {"changes": changes})
        messages.success(request, "Settings saved." if changes else "Settings saved (nothing changed).")
        return redirect("manage_settings")
    context = {"form": form, "settings_row": current, "system": get_system_status(),
               "ai_info": ai_status()}  # Task 6: prompt version and "configured" yes/no, never the key.
    return render(request, "dashboard/platform_settings.html", context)


# --- 3. Audit log -------------------------------------------------------------------------

AUDIT_PAGE_SIZE = 50


def _details_summary(details, limit=3):
    """ "queued: 4, skipped: 1, problem: Echo" for the table (the template escapes it)."""
    if not isinstance(details, dict) or not details:
        return ""
    parts = []
    for key, value in list(details.items())[:limit]:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        text = text if len(text) <= 40 else text[:39] + "…"
        parts.append(f"{key}: {text}")
    more = len(details) - limit
    return ", ".join(parts) + (f" (+{more} more)" if more > 0 else "")


def _filtered_audit_entries(form):
    entries = AuditLog.objects.select_related("actor")
    if not form.is_valid():
        return entries.none() if form.errors else entries
    data = form.cleaned_data
    if data.get("action"):
        entries = entries.filter(action=data["action"])
    if data.get("actor"):
        text = data["actor"].strip()
        entries = entries.filter(
            Q(actor__email__icontains=text) | Q(actor__first_name__icontains=text)
            | Q(actor__last_name__icontains=text)
        )
    # Whole days in Pakistan time (TIME_ZONE = Asia/Karachi).
    if data.get("date_from"):
        entries = entries.filter(created_at__gte=timezone.make_aware(datetime.combine(data["date_from"],
                                                                                      datetime.min.time())))
    if data.get("date_to"):
        next_day = data["date_to"] + timedelta(days=1)
        entries = entries.filter(created_at__lt=timezone.make_aware(datetime.combine(next_day, datetime.min.time())))
    return entries


def _filter_query(request):
    """The current filters as a query string (without the page), for links."""
    keys = ("action", "actor", "date_from", "date_to")
    return urlencode({key: request.GET[key] for key in keys if request.GET.get(key)})


@admin_only
@require_GET
def audit_log(request):
    form = AuditFilterForm(request.GET or None)
    entries = _filtered_audit_entries(form)
    page = Paginator(entries, AUDIT_PAGE_SIZE).get_page(request.GET.get("page"))
    for entry in page.object_list:
        entry.summary = _details_summary(entry.details)
        entry.details_json = json.dumps(entry.details, indent=2, ensure_ascii=False, sort_keys=True, default=str)
    context = {"form": form, "page": page, "filter_query": _filter_query(request)}
    return render(request, "dashboard/audit_log.html", context)


@admin_only
@require_GET
def audit_log_csv(request):
    form = AuditFilterForm(request.GET or None)
    entries = _filtered_audit_entries(form)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="audit-log.csv"'
    response.write(UTF8_BOM)
    writer = csv.writer(response)
    writer.writerow(["Time (Asia/Karachi)", "Actor", "Actor email", "Action", "Target", "Target id", "Details"])
    for entry in entries.iterator(chunk_size=500):
        actor = entry.actor
        writer.writerow([
            timezone.localtime(entry.created_at).strftime("%Y-%m-%d %H:%M:%S"),
            _csv_safe(actor.display_name if actor else "(deleted user)"),
            _csv_safe(actor.email if actor else ""),
            _csv_safe(entry.get_action_display()),
            _csv_safe(entry.target_type),
            entry.target_id if entry.target_id is not None else "",
            _csv_safe(json.dumps(entry.details, ensure_ascii=False, sort_keys=True, default=str)),
        ])
    return response


# --- 4. Failed and stuck submissions ------------------------------------------------------

LIST_LIMIT = 100  # Rows shown per tab (newest first).
INTERNAL_ERROR = Q(status=Submission.Status.INTERNAL_ERROR) | Q(verdict=Verdict.INTERNAL_ERROR)


def _internal_errors():
    return Submission.objects.filter(INTERNAL_ERROR)


def internal_errors_last_day():
    return _internal_errors().filter(created_at__gte=timezone.now() - timedelta(hours=24)).count()


def _rows(queryset):
    return list(
        queryset.select_related("user", "problem", "exam")
        .defer("code", "custom_input", "teacher_feedback")
        .order_by("-created_at", "-id")[:LIST_LIMIT]
    )


@admin_only
@require_GET
def submissions_admin(request):
    tab = request.GET.get("tab", "errors")
    if tab not in ("errors", "stuck"):
        tab = "errors"
    errors_qs, stuck_qs = _internal_errors(), Submission.objects.filter(stuck_filter())
    context = {
        "tab": tab,
        "rows": _rows(errors_qs if tab == "errors" else stuck_qs),
        "total": (errors_qs if tab == "errors" else stuck_qs).count(),
        "limit": LIST_LIMIT,
        "stuck_minutes": STUCK_AFTER_MINUTES,
        "stats": {
            "queued": Submission.objects.filter(status=Submission.Status.QUEUED).count(),
            "running": Submission.objects.filter(status=Submission.Status.RUNNING).count(),
            "errors_day": internal_errors_last_day(),
            "stuck": stuck_qs.count(),
        },
        "queue": get_queue_status(),
    }
    return render(request, "dashboard/submissions_admin.html", context)


def _rejudge(ids, actor):
    """Rejudge these submissions (judge/rejudge.py rules). Returns the counts."""
    counts = {"queued": 0, "skipped_in_progress": 0, "skipped_runs": 0}
    kinds = dict(Submission.objects.filter(pk__in=ids).values_list("pk", "kind"))
    for submission_id in ids:
        if submission_id not in kinds:
            continue
        if kinds[submission_id] != Submission.Kind.SUBMIT:
            counts["skipped_runs"] += 1  # Runs are never scored, so never rejudged.
        elif rejudge_submission(submission_id, actor, log=False):
            counts["queued"] += 1
        else:
            counts["skipped_in_progress"] += 1  # Queued or running right now: never rejudged.
    return counts


def _rejudge_message(request, counts):
    text = f"{counts['queued']} submission(s) queued for rejudging."
    if counts["skipped_in_progress"]:
        text += f" {counts['skipped_in_progress']} skipped: queued or running right now."
    if counts["skipped_runs"]:
        text += f" {counts['skipped_runs']} skipped: Runs are not rejudged."
    (messages.success if counts["queued"] else messages.warning)(request, text)


@admin_only
@require_POST
def submission_rejudge_admin(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    counts = _rejudge([submission.pk], request.user)
    record(request.user, AuditLog.Action.REJUDGE_ADMIN, submission, {"scope": "one", **counts})
    _rejudge_message(request, counts)
    return redirect(f"{reverse('manage_submissions')}?tab=errors")


@admin_only
@require_POST
def submissions_rejudge_all(request):
    """Rejudge the Internal Errors shown on the page: the posted ids, but only those that ARE Internal Errors."""
    posted = []
    for value in request.POST.getlist("ids")[:LIST_LIMIT]:
        if value.isdigit():
            posted.append(int(value))
    ids = list(_internal_errors().filter(pk__in=posted).order_by("created_at", "id").values_list("pk", flat=True))
    counts = _rejudge(ids, request.user)
    record(request.user, AuditLog.Action.REJUDGE_ADMIN, None, {"scope": "all shown", "submission_ids": ids, **counts})
    _rejudge_message(request, counts)
    return redirect(f"{reverse('manage_submissions')}?tab=errors")


@admin_only
@require_POST
def submissions_requeue_stuck(request):
    ids = requeue_stuck()
    record(request.user, AuditLog.Action.REQUEUE_STUCK_ADMIN, None, {"requeued": len(ids), "submission_ids": ids})
    if ids:
        messages.success(request, f"{len(ids)} stuck submission(s) put back in the judging queue.")
    else:
        messages.info(request, "No stuck submissions to requeue.")
    return redirect(f"{reverse('manage_submissions')}?tab=stuck")

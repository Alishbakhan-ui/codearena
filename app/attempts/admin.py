from django.contrib import admin

from .models import CodeDraft, ExamAttempt, ExamNotice, ScoreOverride, TabSwitchEvent


class TabSwitchEventInline(admin.TabularInline):
    model = TabSwitchEvent
    extra = 0
    can_delete = False
    fields = ("created_at", "event_type", "kind")
    readonly_fields = fields


@admin.register(ExamAttempt)
class ExamAttemptAdmin(admin.ModelAdmin):
    list_display = ("student", "exam", "started_at", "ends_at", "submitted_at", "tab_switch_count",
                    "flagged_for_review")
    list_filter = ("flagged_for_review", "flag_decision")
    search_fields = ("student__email", "exam__title")
    readonly_fields = ("joined_at", "flag_reviewed_by", "flag_reviewed_at", "results_emailed_at",
                       "accepted_rules_at", "auto_submitted_at")
    inlines = [TabSwitchEventInline]


@admin.register(CodeDraft)
class CodeDraftAdmin(admin.ModelAdmin):
    list_display = ("student", "problem", "attempt", "language", "updated_at")
    list_filter = ("language",)
    search_fields = ("student__email", "problem__title")


@admin.register(ScoreOverride)
class ScoreOverrideAdmin(admin.ModelAdmin):
    """Overrides are made and removed on the results pages (with the audit log); here only to look."""

    list_display = ("attempt", "problem", "original_score", "new_score", "teacher", "created_at", "removed_at")
    list_filter = ("removed_at",)
    search_fields = ("attempt__student__email", "attempt__exam__title", "problem__title")
    readonly_fields = ("attempt", "problem", "original_score", "new_score", "reason", "teacher", "created_at",
                       "removed_at", "removed_by")

    def has_add_permission(self, request):
        return False


@admin.register(ExamNotice)
class ExamNoticeAdmin(admin.ModelAdmin):
    """Who got the "test assigned" / "reminder" email. Read-only."""

    list_display = ("exam", "student", "kind", "created_at")
    list_filter = ("kind",)
    search_fields = ("student__email", "exam__title")
    readonly_fields = ("exam", "student", "kind", "created_at")

    def has_add_permission(self, request):
        return False

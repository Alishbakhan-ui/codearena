from django.contrib import admin

from .models import CodeDraft, ExamAttempt, TabSwitchEvent


class TabSwitchEventInline(admin.TabularInline):
    model = TabSwitchEvent
    extra = 0
    can_delete = False
    fields = ("created_at", "kind")
    readonly_fields = fields


@admin.register(ExamAttempt)
class ExamAttemptAdmin(admin.ModelAdmin):
    list_display = ("student", "exam", "started_at", "ends_at", "submitted_at", "tab_switch_count",
                    "flagged_for_review")
    list_filter = ("flagged_for_review",)
    search_fields = ("student__email", "exam__title")
    readonly_fields = ("joined_at",)
    inlines = [TabSwitchEventInline]


@admin.register(CodeDraft)
class CodeDraftAdmin(admin.ModelAdmin):
    list_display = ("student", "problem", "attempt", "language", "updated_at")
    list_filter = ("language",)
    search_fields = ("student__email", "problem__title")

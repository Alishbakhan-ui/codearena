from django.contrib import admin

from .models import AIReview, AITestCaseRequest, Submission, SubmissionJudgeHistory, TestResult


class TestResultInline(admin.TabularInline):
    model = TestResult
    extra = 0
    can_delete = False
    fields = ("test_case", "is_custom_input", "is_hidden", "verdict", "time_ms", "exit_code")
    readonly_fields = fields


class SubmissionJudgeHistoryInline(admin.TabularInline):
    """Earlier results, saved on each rejudge. Read-only."""

    model = SubmissionJudgeHistory
    extra = 0
    can_delete = False
    fields = ("judged_at", "verdict", "test_score")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "problem", "kind", "language", "status", "verdict", "passed_count",
                    "total_count", "test_score", "created_at")
    list_filter = ("status", "verdict", "kind", "language", "auto_submitted")
    search_fields = ("user__email", "problem__title")
    readonly_fields = ("created_at", "started_at", "finished_at", "feedback_updated_at")
    inlines = [TestResultInline, SubmissionJudgeHistoryInline]


@admin.register(TestResult)
class TestResultAdmin(admin.ModelAdmin):
    list_display = ("submission", "test_case", "is_hidden", "verdict", "time_ms", "exit_code")
    list_filter = ("verdict", "is_hidden")


class ReadOnlyAdmin(admin.ModelAdmin):
    """Shown for checking only: written by the AI judge, never edited by hand."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AIReview)
class AIReviewAdmin(ReadOnlyAdmin):
    list_display = ("submission", "status", "assessment", "score", "confidence", "prompt_version", "model",
                    "flag_reason", "created_at", "finished_at")
    list_filter = ("status", "assessment", "prompt_version", "hard_coded_suspected", "prompt_injection_detected")
    search_fields = ("submission__user__email", "submission__problem__title")


@admin.register(AITestCaseRequest)
class AITestCaseRequestAdmin(ReadOnlyAdmin):
    list_display = ("problem", "requested_by", "status", "added_count", "model", "created_at", "finished_at")
    list_filter = ("status",)
    search_fields = ("problem__title",)

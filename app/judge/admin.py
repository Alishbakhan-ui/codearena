from django.contrib import admin

from .models import Submission, TestResult


class TestResultInline(admin.TabularInline):
    model = TestResult
    extra = 0
    can_delete = False
    fields = ("test_case", "is_custom_input", "is_hidden", "verdict", "time_ms", "exit_code")
    readonly_fields = fields


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "problem", "kind", "language", "status", "verdict", "passed_count",
                    "total_count", "test_score", "created_at")
    list_filter = ("status", "verdict", "kind", "language")
    search_fields = ("user__email", "problem__title")
    readonly_fields = ("created_at", "started_at", "finished_at")
    inlines = [TestResultInline]


@admin.register(TestResult)
class TestResultAdmin(admin.ModelAdmin):
    list_display = ("submission", "test_case", "is_hidden", "verdict", "time_ms", "exit_code")
    list_filter = ("verdict", "is_hidden")

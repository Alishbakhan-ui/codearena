from django.contrib import admin

from .models import Exam, ExamProblem, Problem, ReferenceSolution, StarterCode, TestCase


class TestCaseInline(admin.TabularInline):
    model = TestCase
    extra = 0
    fields = ("order", "input_data", "expected_output", "is_hidden", "weight")


class StarterCodeInline(admin.StackedInline):
    model = StarterCode
    extra = 0


@admin.register(Problem)
class ProblemAdmin(admin.ModelAdmin):
    list_display = ("title", "difficulty", "status", "reference_check_status", "created_by", "updated_at")
    list_filter = ("status", "difficulty", "reference_check_status")
    search_fields = ("title", "slug", "tags")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = ("created_at", "updated_at")
    inlines = [TestCaseInline, StarterCodeInline]


@admin.register(StarterCode)
class StarterCodeAdmin(admin.ModelAdmin):
    list_display = ("problem", "language")
    list_filter = ("language",)


@admin.register(ReferenceSolution)
class ReferenceSolutionAdmin(admin.ModelAdmin):
    list_display = ("problem", "language")
    list_filter = ("language",)


@admin.register(TestCase)
class TestCaseAdmin(admin.ModelAdmin):
    list_display = ("problem", "order", "is_hidden", "weight")
    list_filter = ("is_hidden",)


class ExamProblemInline(admin.TabularInline):
    model = ExamProblem
    extra = 0


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ("title", "opens_at", "closes_at", "access_code", "is_published", "results_released",
                    "created_by")
    list_filter = ("is_published", "results_released", "scoring_mode")
    search_fields = ("title", "access_code")
    filter_horizontal = ("assigned_students",)
    # The password is a hash: typing into it here would store plain text, so it is read-only.
    readonly_fields = ("access_code", "password", "created_at")
    inlines = [ExamProblemInline]


@admin.register(ExamProblem)
class ExamProblemAdmin(admin.ModelAdmin):
    list_display = ("exam", "order", "problem")

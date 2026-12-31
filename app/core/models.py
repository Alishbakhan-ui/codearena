"""Models shared by the whole site."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from problems.constants import Language, default_allowed_languages


class AuditLog(models.Model):
    """
    Who did what to which object. Written by core.audit.record(); only read
    afterwards (Django admin shows it read-only; a site page comes later).
    """

    class Action(models.TextChoices):
        RESULTS_RELEASED = "results_released", "Results released"
        RESULTS_HIDDEN = "results_hidden", "Results hidden"
        SCORE_OVERRIDDEN = "score_overridden", "Score overridden"
        OVERRIDE_REMOVED = "override_removed", "Override removed"
        REJUDGE_ONE = "rejudge_one", "Rejudge (one submission)"
        REJUDGE_PROBLEM = "rejudge_problem", "Rejudge (all submissions of a problem)"
        FLAG_CLEARED = "flag_cleared", "Flag cleared"
        FLAG_KEPT = "flag_kept", "Flag kept"
        STANDINGS_SWITCHED = "standings_switched", "Standings switched"
        AI_FEEDBACK_SWITCHED = "ai_feedback_switched", "AI feedback switched"
        # Admin tools (dashboard/admin_views.py).
        STUDENTS_IMPORTED = "students_imported", "Students imported"
        SETTINGS_CHANGED = "settings_changed", "Platform settings changed"
        REJUDGE_ADMIN = "rejudge_admin", "Rejudge (admin)"
        REQUEUE_STUCK_ADMIN = "requeue_stuck_admin", "Requeue stuck submissions (admin)"
        # AI judge (Task 6, judge/ai_review.py and judge/ai_testcases.py).
        AI_REVIEW_RERUN_ONE = "ai_review_rerun_one", "AI review re-run (one submission)"
        AI_REVIEW_RERUN_PROBLEM = "ai_review_rerun_problem", "AI review re-run (all submissions of a problem)"
        AI_TEST_CASES_ADDED = "ai_test_cases_added", "AI test cases added"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_entries"
    )
    action = models.CharField(max_length=40, choices=Action.choices)
    target_type = models.CharField(max_length=60)  # "app_label.model", e.g. "problems.exam".
    target_id = models.PositiveBigIntegerField(null=True, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "audit log entry"
        verbose_name_plural = "audit log"

    def __str__(self):
        return f"{self.get_action_display()} by {self.actor or '(deleted user)'} on {self.target_type} {self.target_id}"


def default_run_rate_limit_per_minute():
    """The value from .env (RUN_RATE_LIMIT_PER_MINUTE) when the settings row is first created."""
    return int(getattr(settings, "RUN_RATE_LIMIT_PER_MINUTE", 10))


def default_run_rate_limit_per_hour():
    return int(getattr(settings, "RUN_RATE_LIMIT_PER_HOUR", 30))


class PlatformSettings(models.Model):
    """
    Site-wide settings the admin changes on /manage/settings/. There is only
    ever one row (pk=1). Read it through core.platform (cached for a few
    seconds); never store secrets here: API keys and passwords stay in .env.
    """

    SINGLETON_PK = 1

    enabled_languages = models.JSONField(default=default_allowed_languages)
    # Pre-filled on NEW problems and tests only (same limits as Problem / Exam).
    default_time_limit_ms = models.PositiveIntegerField(
        default=2000, validators=[MinValueValidator(100), MaxValueValidator(10000)]
    )
    default_memory_limit_mb = models.PositiveIntegerField(
        default=256, validators=[MinValueValidator(32), MaxValueValidator(1024)]
    )
    default_max_submissions = models.PositiveIntegerField(
        default=10, validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    # The admin's switch for the AI judge (Task 6, judge/ai_review.py via core.platform.is_ai_judge_enabled).
    ai_judge_enabled = models.BooleanField(default=False)
    ai_feedback_to_students_default = models.BooleanField(default=False)
    # Run rate limit (judge/ratelimit.py). 0 switches that window off, like in .env.
    run_rate_limit_per_minute = models.PositiveIntegerField(
        default=default_run_rate_limit_per_minute, validators=[MaxValueValidator(1000)]
    )
    run_rate_limit_per_hour = models.PositiveIntegerField(
        default=default_run_rate_limit_per_hour, validators=[MaxValueValidator(10000)]
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "platform settings"
        verbose_name_plural = "platform settings"

    def __str__(self):
        return "Platform settings"

    def clean(self):
        languages = self.enabled_languages
        if not isinstance(languages, list) or not languages:
            raise ValidationError({"enabled_languages": "Keep at least one language enabled."})
        if any(language not in Language.values for language in languages):
            raise ValidationError({"enabled_languages": "Unknown language."})

    def save(self, *args, **kwargs):
        self.pk = self.SINGLETON_PK  # Always the same single row.
        super().save(*args, **kwargs)

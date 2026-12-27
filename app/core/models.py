"""Models shared by the whole site."""
from django.conf import settings
from django.db import models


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

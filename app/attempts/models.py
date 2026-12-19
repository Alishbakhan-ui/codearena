"""
The student side of a test: attempts, tab-switch records and code drafts.

An ExamAttempt is created when a student joins a test with its access code.
Its timer starts only when the student presses "Start test":
    ends_at = start + the test's duration, but never after the test closes.

SECURITY: see problems/models.py. Nothing in this app may ever send a hidden
test case (or a program's output or stderr for one) to a student.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from problems.constants import Language

# After this many tab switches the attempt is flagged for the teacher to review.
FLAG_AFTER_TAB_SWITCHES = 3


class ExamAttempt(models.Model):
    """One student's attempt at one test (one per student per test)."""

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="exam_attempts",
        limit_choices_to={"role": "student"},
    )
    exam = models.ForeignKey("problems.Exam", on_delete=models.CASCADE, related_name="attempts")
    joined_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)  # Set by "Start test".
    ends_at = models.DateTimeField(null=True, blank=True)  # Start + duration, never after the test closes.
    tab_switch_count = models.PositiveIntegerField(default=0)
    flagged_for_review = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(null=True, blank=True)  # Set when the student finishes early.

    class Meta:
        ordering = ["-joined_at"]
        constraints = [
            models.UniqueConstraint(fields=["student", "exam"], name="one_attempt_per_student_per_exam"),
        ]

    def __str__(self):
        return f"{self.student} – {self.exam}"

    @property
    def deadline(self):
        """When this attempt ends: ends_at, or earlier if the teacher moved the closing time forward."""
        if self.ends_at is None:
            return None
        return min(self.ends_at, self.exam.closes_at)

    def state(self, now=None):
        """
        upcoming  joined, the test has not opened yet
        ready     the test is open, the student has not started
        running   started, time left, not finished
        finished  started, and time is up or the student finished early
        missed    never started, and the test has closed
        """
        now = now or timezone.now()
        if self.started_at is None:
            if now >= self.exam.closes_at:
                return "missed"
            return "upcoming" if now < self.exam.opens_at else "ready"
        if self.submitted_at is not None or now >= self.deadline:
            return "finished"
        return "running"

    def is_running(self, now=None):
        return self.state(now) == "running"

    def can_work(self, now=None):
        """May the student run, submit and save code right now? (Checked on the server.)"""
        return self.exam.is_published and self.is_running(now)

    def seconds_left(self, now=None):
        if not self.is_running(now):
            return 0
        return max(0, int((self.deadline - (now or timezone.now())).total_seconds()))


class TabSwitchEvent(models.Model):
    """The student left the test window once (page hidden or window lost focus)."""

    class Kind(models.TextChoices):
        HIDDEN = "hidden", "Page hidden"
        BLUR = "blur", "Window lost focus"

    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name="tab_switches")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.HIDDEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Tab switch of {self.attempt} at {self.created_at:%H:%M:%S}"


class CodeDraft(models.Model):
    """The latest code in a student's editor, one per problem, attempt and language (autosave)."""

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="code_drafts")
    problem = models.ForeignKey("problems.Problem", on_delete=models.CASCADE, related_name="code_drafts")
    # Null: practice outside a test (not used yet).
    attempt = models.ForeignKey(
        ExamAttempt, on_delete=models.CASCADE, null=True, blank=True, related_name="code_drafts"
    )
    language = models.CharField(max_length=10, choices=Language.choices)
    code = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "problem", "attempt", "language"], name="unique_code_draft"
            ),
            # In SQL, NULL is never equal to NULL, so the constraint above does not
            # cover drafts without an attempt. This one does.
            models.UniqueConstraint(
                fields=["student", "problem", "language"],
                condition=models.Q(attempt__isnull=True),
                name="unique_practice_code_draft",
            ),
        ]

    def __str__(self):
        return f"Draft of {self.student} – {self.problem} ({self.get_language_display()})"

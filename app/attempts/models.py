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

    class FlagDecision(models.TextChoices):
        KEPT = "kept", "Flag kept"
        CLEARED = "cleared", "Flag cleared"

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

    # --- Teacher side (task 5B) ---
    # Overall comment on the attempt. Students see it only after results are released.
    teacher_comment = models.TextField(blank=True)
    # The teacher's review of a flag. Nothing happens to the student automatically.
    flag_decision = models.CharField(max_length=10, choices=FlagDecision.choices, blank=True)
    flag_note = models.CharField(max_length=500, blank=True)
    flag_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    flag_reviewed_at = models.DateTimeField(null=True, blank=True)
    # When the results email was queued. Set once, so releasing again never emails twice.
    results_emailed_at = models.DateTimeField(null=True, blank=True)

    # --- Exam side (task 5C-2) ---
    # When the student ticked "I understand" on the integrity notice. Start test
    # is refused without it (attempts/services.py start_attempt).
    accepted_rules_at = models.DateTimeField(null=True, blank=True)
    # When the server auto-submit for this attempt ran (attempts/autosubmit.py).
    # Set once, so a task delivered twice never submits twice.
    auto_submitted_at = models.DateTimeField(null=True, blank=True)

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
    """
    One exam integrity event (the model keeps its old name, so nothing that
    uses it breaks):

    event_type  tab_switch       the student left the test window (counted in
                                 ExamAttempt.tab_switch_count, 3+ flag the attempt)
                paste_attempt    a paste or drop into the editor was blocked
                fullscreen_exit  the student left fullscreen
    kind        how a tab switch was noticed (page hidden / window lost focus);
                empty for the other event types.

    Nothing happens to the student automatically; the teacher sees the list.
    """

    class Kind(models.TextChoices):
        HIDDEN = "hidden", "Page hidden"
        BLUR = "blur", "Window lost focus"

    class EventType(models.TextChoices):
        TAB_SWITCH = "tab_switch", "Tab switch"
        PASTE_ATTEMPT = "paste_attempt", "Paste attempt"
        FULLSCREEN_EXIT = "fullscreen_exit", "Left fullscreen"

    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name="tab_switches")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.HIDDEN, blank=True)
    event_type = models.CharField(max_length=20, choices=EventType.choices, default=EventType.TAB_SWITCH)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.get_event_type_display()} of {self.attempt} at {self.created_at:%H:%M:%S}"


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


class ScoreOverride(models.Model):
    """
    A teacher's manual score for one problem of one attempt (see attempts/grading.py).

    Rows are never deleted: the newest one without removed_at counts, and
    "Remove override" sets removed_at, so the history and the original score
    always stay visible.
    """

    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name="score_overrides")
    problem = models.ForeignKey("problems.Problem", on_delete=models.CASCADE, related_name="score_overrides")
    original_score = models.FloatField()  # The computed score when the override was made.
    new_score = models.FloatField()
    reason = models.TextField()
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="score_overrides_made",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Override {self.original_score} -> {self.new_score} ({self.attempt}, {self.problem})"

    @property
    def is_active(self):
        return self.removed_at is None


class ExamNotice(models.Model):
    """
    "This student got this email about this test" (task 5C-2), so the
    "test assigned" and "reminder" emails go out at most once per student and
    test, even when a teacher publishes twice or a Celery task runs twice.
    The unique constraint is the guarantee; attempts/notices.py relies on it.
    """

    class Kind(models.TextChoices):
        ASSIGNED = "assigned", "Test assigned"
        REMINDER = "reminder", "Reminder"

    exam = models.ForeignKey("problems.Exam", on_delete=models.CASCADE, related_name="notices")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="exam_notices")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["exam", "student", "kind"], name="one_exam_notice_per_kind"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} email to {self.student} for {self.exam}"

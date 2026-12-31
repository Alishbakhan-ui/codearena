"""
Submissions and their per-test-case results.

SECURITY: TestResult rows of hidden test cases (is_hidden=True) contain the
program's output for hidden inputs. Like hidden test cases themselves
(see problems/models.py), they must never be shown to students.
"""
from django.conf import settings
from django.db import models

from problems.constants import Language

from .constants import Verdict


class Submission(models.Model):
    class Kind(models.TextChoices):
        RUN = "run", "Run (public tests)"
        SUBMIT = "submit", "Submit (all tests)"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        FINISHED = "finished", "Finished"
        INTERNAL_ERROR = "internal_error", "Internal error"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    problem = models.ForeignKey("problems.Problem", on_delete=models.CASCADE, related_name="submissions")
    exam = models.ForeignKey(
        "problems.Exam", on_delete=models.CASCADE, null=True, blank=True, related_name="submissions"
    )
    language = models.CharField(max_length=10, choices=Language.choices)
    code = models.TextField()
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SUBMIT)
    custom_input = models.TextField(blank=True)  # Only used for runs.

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    verdict = models.CharField(max_length=3, choices=Verdict.choices, blank=True)  # Blank until finished.
    passed_count = models.PositiveIntegerField(default=0)
    total_count = models.PositiveIntegerField(default=0)
    max_time_ms = models.PositiveIntegerField(default=0)
    max_memory_kb = models.PositiveIntegerField(default=0)  # 0 = not measured.
    compile_output = models.TextField(blank=True)  # At most 10 KB.

    test_score = models.FloatField(null=True, blank=True)  # Only for "submit".
    ai_score = models.FloatField(null=True, blank=True)  # Set by the AI judge (later task).
    final_score = models.FloatField(null=True, blank=True)  # Test + AI score (later task).
    flagged_for_review = models.BooleanField(default=False)
    # Made by the auto-submit when the test time ran out (attempts/autosubmit.py), not by a click.
    auto_submitted = models.BooleanField(default=False)
    # The teacher's feedback on this submission. Students see it only after results are released.
    teacher_feedback = models.TextField(blank=True)
    feedback_updated_at = models.DateTimeField(null=True, blank=True)

    attempts = models.PositiveIntegerField(default=0)  # How many times the worker started judging it.
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            # Used for "only one submission in progress per user per problem".
            models.Index(fields=["user", "problem", "status"], name="submission_in_progress_idx"),
        ]

    def __str__(self):
        return f"#{self.pk} {self.user} – {self.problem} ({self.get_status_display()})"

    @property
    def is_done(self):
        return self.status in (self.Status.FINISHED, self.Status.INTERNAL_ERROR)


class TestResult(models.Model):
    """The result of one test case (or of the custom input) for a submission."""

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="results")
    # Null for the custom input (and if the test case was deleted later).
    test_case = models.ForeignKey("problems.TestCase", on_delete=models.SET_NULL, null=True, blank=True)
    is_custom_input = models.BooleanField(default=False)
    is_hidden = models.BooleanField(default=False)
    verdict = models.CharField(max_length=3, choices=Verdict.choices, blank=True)  # Blank: custom input ran fine.
    time_ms = models.PositiveIntegerField(default=0)
    memory_kb = models.PositiveIntegerField(default=0)
    exit_code = models.IntegerField(null=True, blank=True)
    actual_output = models.TextField(blank=True)  # At most 10 KB.
    stderr = models.TextField(blank=True)  # At most 10 KB.

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"Result {self.pk} of submission {self.submission_id}: {self.verdict or '-'}"


class SubmissionJudgeHistory(models.Model):
    """An earlier result of a submission, saved each time a teacher rejudges it (judge/rejudge.py)."""

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="judge_history")
    verdict = models.CharField(max_length=3, choices=Verdict.choices, blank=True)
    test_score = models.FloatField(null=True, blank=True)
    judged_at = models.DateTimeField()  # When this earlier result was made.

    class Meta:
        ordering = ["-judged_at", "-id"]
        verbose_name_plural = "submission judge history"

    def __str__(self):
        return f"Earlier result of submission {self.submission_id}: {self.verdict or '-'}"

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


class AIReview(models.Model):
    """
    The AI judge's second opinion on one student Submit (Task 6). At most one
    per submission (a re-run resets the same row). The test score is saved
    before this exists and never depends on it: see judge/ai_review.py.

    SECURITY: raw_response is for teachers and admins only (never students);
    error_message is a short fixed text and never holds the API key.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    class Assessment(models.TextChoices):  # The values of judge/ai_judge/schema.py.
        CORRECT = "correct", "Correct"
        PARTIALLY_CORRECT = "partially_correct", "Partly correct"
        INCORRECT = "incorrect", "Incorrect"
        SUSPICIOUS = "suspicious", "Suspicious"

    class QualityRating(models.TextChoices):
        POOR = "poor", "Poor"
        FAIR = "fair", "Fair"
        GOOD = "good", "Good"
        EXCELLENT = "excellent", "Excellent"

    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name="ai_review")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    # Each start (and re-run) gets a new run_id; an older task's result is dropped.
    run_id = models.CharField(max_length=32, blank=True)
    prompt_version = models.CharField(max_length=20, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=100, blank=True)

    # The validated answer (judge/ai_judge/schema.py AIAssessment).
    assessment = models.CharField(max_length=20, choices=Assessment.choices, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)  # 0-100.
    reasoning = models.TextField(blank=True)
    issues = models.JSONField(default=list, blank=True)
    time_complexity = models.CharField(max_length=100, blank=True)
    space_complexity = models.CharField(max_length=100, blank=True)
    code_quality_rating = models.CharField(max_length=10, choices=QualityRating.choices, blank=True)
    code_quality_comments = models.TextField(blank=True)
    hard_coded_suspected = models.BooleanField(default=False)
    prompt_injection_detected = models.BooleanField(default=False)
    confidence = models.FloatField(null=True, blank=True)  # 0-1.

    flag_reason = models.CharField(max_length=300, blank=True)  # Why the submission was flagged (empty: not by AI).
    raw_response = models.TextField(blank=True)  # At most 10 KB. Teachers and admins only.
    error_message = models.CharField(max_length=300, blank=True)  # Why it failed or was skipped. No secrets.
    created_at = models.DateTimeField(auto_now_add=True)
    # When it was last queued (first review and every re-run). A pending review queued
    # long ago (or with none: rows from before this field) is stuck and may be re-run.
    queued_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    RESULT_FIELDS = (
        "assessment", "score", "reasoning", "issues", "time_complexity", "space_complexity",
        "code_quality_rating", "code_quality_comments", "hard_coded_suspected", "prompt_injection_detected",
        "confidence", "flag_reason", "raw_response", "error_message", "finished_at",
    )

    class Meta:
        verbose_name = "AI review"

    def __str__(self):
        return f"AI review of submission {self.submission_id}: {self.get_status_display()}"

    def clear_result(self):
        """Empty every result field (before a new run)."""
        for name in self.RESULT_FIELDS:
            default = self._meta.get_field(name).get_default()
            setattr(self, name, default)

    @property
    def is_done(self):
        return self.status == self.Status.DONE and self.score is not None


class AITestCaseRequest(models.Model):
    """
    One "Suggest test cases with AI" run on a problem's Test cases tab (Task 6).
    The AI suggests inputs; the reference solution computes the expected
    outputs in the sandbox. Nothing becomes a TestCase until the teacher
    presses "Add selected". Teachers and admins only (holds test data).
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Running"
        DONE = "done", "Ready for review"
        FAILED = "failed", "Failed"
        ADDED = "added", "Added"

    problem = models.ForeignKey("problems.Problem", on_delete=models.CASCADE, related_name="ai_test_case_requests")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    prompt_version = models.CharField(max_length=20, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=100, blank=True)
    # [{"input", "reason"}] from the AI, then [{"input", "expected", "reason"}] once the reference ran them.
    suggestions = models.JSONField(default=list, blank=True)
    # [{"input", "ai_reason", "reason"}]: inputs that were dropped, and why.
    discarded = models.JSONField(default=list, blank=True)
    error_message = models.CharField(max_length=300, blank=True)
    added_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "AI test case request"

    def __str__(self):
        return f"AI test cases for {self.problem_id}: {self.get_status_display()}"

    @property
    def ready(self):
        """Suggestions that ran on the reference solution (have an expected output)."""
        return [item for item in self.suggestions if "expected" in item]

from django.db import models


class Verdict(models.TextChoices):
    ACCEPTED = "AC", "Accepted"
    WRONG_ANSWER = "WA", "Wrong Answer"
    COMPILATION_ERROR = "CE", "Compilation Error"
    RUNTIME_ERROR = "RE", "Runtime Error"
    TIME_LIMIT_EXCEEDED = "TLE", "Time Limit Exceeded"
    MEMORY_LIMIT_EXCEEDED = "MLE", "Memory Limit Exceeded"
    OUTPUT_LIMIT_EXCEEDED = "OLE", "Output Limit Exceeded"
    # A problem with Docker or the platform. Never the student's fault.
    INTERNAL_ERROR = "IE", "Internal Error"


# Stored output, error and compiler messages are cut to this size.
STORED_TEXT_LIMIT = 10 * 1024  # 10 KB

# Submissions stuck in "queued" or "running" longer than this are re-queued
# by "python manage.py requeue_stuck". The judge task's hard time limit
# (judge/tasks.py) is shorter, so a task that is still working is never
# started a second time.
STUCK_AFTER_MINUTES = 10

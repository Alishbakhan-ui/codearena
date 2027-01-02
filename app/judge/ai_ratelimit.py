"""
Rate limit for the AI re-run buttons, so one teacher cannot use up the AI
provider's plan. Same Redis cache counter pattern as the Run limit
(judge/ratelimit.py, whose counter helpers are reused; the Run limit itself
is unchanged): fixed clock windows, cache.add() + cache.incr(), and a
refused press is taken back, so it is never counted.

    "Re-run AI review"   at most 10 per user per minute
    "Re-run AI for all"  at most 2 per user per 10 minutes

Admins follow the same limits.
"""
import math
import time

from .ratelimit import _count, _uncount

RERUN_ONE = "one"
RERUN_PROBLEM = "problem"
# kind -> (window in seconds, presses allowed in one window)
LIMITS = {
    RERUN_ONE: (60, 10),
    RERUN_PROBLEM: (10 * 60, 2),
}


def _now():
    return time.time()  # Replaced in tests, to stay inside one window.


def take_ai_rerun_slot(kind, user_id, now=None):
    """
    Count one press for this user. Returns 0 if it is allowed, otherwise the
    whole seconds (at least 1) to wait; a refused press is not counted.
    `now` (seconds since the epoch) is only for tests.
    """
    seconds, limit = LIMITS[kind]
    now = _now() if now is None else now
    window = int(now // seconds)
    window_end = (window + 1) * seconds
    key = f"ai-rerun-rate:{kind}:{user_id}:{window}"
    count = _count(key, timeout=int(window_end - now) + 5)
    if count > limit:
        _uncount(key)
        return max(1, math.ceil(window_end - now))
    return 0


def wait_text(seconds):
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    minutes = math.ceil(seconds / 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def too_many_ai_reruns_message(seconds):
    return f"Too many AI re-runs. Try again in {wait_text(seconds)}."

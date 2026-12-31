"""
Rate limit for "Run" (public tests + custom input), stored in the Redis cache
the same way as the login lockout (accounts/lockout.py): cache.add() creates
a counter with a timeout, cache.incr() counts atomically.

At most N runs per user per minute and M per hour. N and M come from the
admin's platform settings (/manage/settings/), or from
settings.RUN_RATE_LIMIT_PER_MINUTE / _PER_HOUR (.env, defaults 10 and 30)
until those are saved (core.platform.run_rate_limits). Submit is not
limited here: it has the per-problem submission limit of the test.

The windows are fixed clock windows (this minute, this hour), so the time to
wait is simply "until the window ends" and needs no extra stored state.
A refused run is not counted (its increments are taken back), so clicking
Run again and again while refused does not use up the hourly allowance.
"""
import math
import time

from django.core.cache import cache

from core.platform import run_rate_limits

MINUTE = 60
HOUR = 60 * 60


def _limits():
    per_minute, per_hour = run_rate_limits()
    return [(MINUTE, int(per_minute)), (HOUR, int(per_hour))]


def _count(key, timeout):
    """Add 1 to the counter (created with the timeout if it does not exist) and return the new value."""
    cache.add(key, 0, timeout=timeout)
    try:
        return cache.incr(key)
    except ValueError:
        # The key expired between add() and incr(): start it again.
        cache.add(key, 0, timeout=timeout)
        return cache.incr(key)


def _uncount(key):
    try:
        cache.decr(key)
    except ValueError:
        pass  # Already expired: nothing to take back.


def take_run_slot(user_id, now=None):
    """
    Count one Run for this user. Returns 0 if it is allowed, otherwise the
    number of whole seconds (at least 1) until the user may run again; a
    refused run is not counted. A limit of 0 or less switches that window off.
    `now` (seconds since the epoch) is only for tests.
    """
    now = time.time() if now is None else now
    counted = []
    wait = 0.0
    for seconds, limit in _limits():
        if limit <= 0:
            continue
        window = int(now // seconds)
        window_end = (window + 1) * seconds
        key = f"run-rate:{user_id}:{seconds}:{window}"
        # Lives a little past the end of its window, then Redis drops it.
        count = _count(key, timeout=int(window_end - now) + 5)
        counted.append(key)
        if count > limit:
            wait = max(wait, window_end - now)
    if wait > 0:
        for key in counted:
            _uncount(key)
        return max(1, math.ceil(wait))
    return 0


def too_many_runs_message(seconds):
    return f"Too many runs. Try again in {seconds} seconds."

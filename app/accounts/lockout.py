"""
Login lockout, stored in the Redis cache.

Each failed login adds 1 to two counters: one for the email that was tried
and one for the IP address it came from. A counter lives for 15 minutes from
the first failure. When either counter reaches 5, that email or IP is locked
for 15 minutes and every login attempt from it is refused, even with the
right password.
"""
from django.core.cache import cache

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60  # Failures are counted over 15 minutes.
LOCK_SECONDS = 15 * 60  # How long a lock lasts.


def _keys(email, ip):
    return [f"login-failures:email:{email}", f"login-failures:ip:{ip}"]


def _lock_key(counter_key):
    return counter_key.replace("login-failures:", "login-lock:")


def get_client_ip(request):
    # REMOTE_ADDR is set by the server and cannot be faked by the client.
    # (We do not trust the X-Forwarded-For header, which anyone can send.)
    return request.META.get("REMOTE_ADDR", "unknown")


def is_locked(email, ip):
    return any(cache.get(_lock_key(key)) for key in _keys(email, ip))


def record_failure(email, ip):
    """Count one failed attempt. Returns True if this attempt caused a lock."""
    locked = False
    for key in _keys(email, ip):
        # add() only sets the key if it does not exist yet, so the
        # 15-minute window starts at the first failure.
        cache.add(key, 0, timeout=WINDOW_SECONDS)
        failures = cache.incr(key)
        if failures >= MAX_FAILURES:
            cache.set(_lock_key(key), True, timeout=LOCK_SECONDS)
            cache.delete(key)
            locked = True
    return locked


def clear_failures(email):
    """After a successful login, forget the failures for that email."""
    cache.delete(f"login-failures:email:{email}")

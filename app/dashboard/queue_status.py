"""Read the Celery queue status for the admin panel. Never raises."""
import logging

from config.celery import app as celery_app
from core.views import check_queue

logger = logging.getLogger(__name__)

UNAVAILABLE = "unavailable"


def get_queue_status():
    status = {"worker": UNAVAILABLE, "active": UNAVAILABLE, "reserved": UNAVAILABLE}

    # Celery talks to the worker through Redis. If Redis is down, stop here
    # instead of waiting for Celery's reconnect attempts.
    if check_queue() != "ok":
        return status

    try:
        replies = celery_app.control.ping(timeout=1)
        if not replies:
            return status
        status["worker"] = "online"

        # limit=len(replies): stop waiting as soon as every worker has answered.
        inspector = celery_app.control.inspect(timeout=1, limit=len(replies))
        active = inspector.active()
        reserved = inspector.reserved()
        if active is not None:
            status["active"] = sum(len(tasks) for tasks in active.values())
        if reserved is not None:
            status["reserved"] = sum(len(tasks) for tasks in reserved.values())
    except Exception:
        logger.exception("Could not read the Celery queue status")

    return status

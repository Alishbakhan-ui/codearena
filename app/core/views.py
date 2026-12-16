import logging

import redis
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from config.celery import app as celery_app

logger = logging.getLogger(__name__)

OK = "ok"
ERROR = "error"
UNAVAILABLE = "unavailable"


def check_database():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return OK
    except Exception:
        logger.exception("Health check: database failed")
        return ERROR


def check_queue():
    try:
        client = redis.Redis.from_url(
            settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2
        )
        client.ping()
        return OK
    except Exception:
        logger.exception("Health check: Redis failed")
        return ERROR


def check_runner():
    """At least one Celery worker must answer a ping within 2 seconds."""
    try:
        replies = celery_app.control.ping(timeout=2)
        return OK if replies else UNAVAILABLE
    except Exception:
        logger.exception("Health check: Celery ping failed")
        return UNAVAILABLE


@require_GET
def health(request):
    database = check_database()
    queue = check_queue()
    # Celery talks to workers through Redis; if Redis is down the ping
    # could block on reconnects, so skip it and report the runner as unavailable.
    runner = check_runner() if queue == OK else UNAVAILABLE

    checks = {"database": database, "queue": queue, "runner": runner}
    healthy = all(value == OK for value in checks.values())
    body = {"status": OK if healthy else ERROR, **checks}
    return JsonResponse(body, status=200 if healthy else 503)

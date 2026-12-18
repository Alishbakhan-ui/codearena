import logging

import redis
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from config.celery import app as celery_app
from judge.tasks import ping_docker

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
    """
    1. At least one Celery worker must answer a ping within 2 seconds.
    2. The worker must reach the Docker daemon: the tiny ping_docker task
       must return True within 2 seconds.
    Note: if every worker process is busy judging, step 2 can take longer
    than 2 seconds and the runner is reported as unavailable until one is free.
    """
    try:
        # limit=1: stop waiting as soon as one worker has answered.
        if not celery_app.control.ping(timeout=2, limit=1):
            return UNAVAILABLE
        docker_ok = ping_docker.apply_async(expires=10).get(timeout=2)
        return OK if docker_ok else UNAVAILABLE
    except Exception:
        logger.exception("Health check: runner check failed")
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

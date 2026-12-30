"""
The read-only "System" section of /manage/settings/. Never raises and never
returns a secret: for the AI API key only whether one is configured.
Reuses the /health checks (core/views.py) and judge.tasks.ping_docker.
"""
import logging

from django.conf import settings

from config.celery import app as celery_app
from core.views import OK, check_queue
from judge.tasks import check_runner_images, ping_docker

logger = logging.getLogger(__name__)

UNKNOWN = "unknown"


def _worker_checks():
    """(worker, docker, images) as text values and a dict {image: bool}."""
    if check_queue() != OK:
        return "unavailable", UNKNOWN, {}
    try:
        if not celery_app.control.ping(timeout=1, limit=1):
            return "offline", UNKNOWN, {}
        docker_ok = ping_docker.apply_async(expires=10).get(timeout=3)
        if not docker_ok:
            return "online", "unavailable", {}
        images = check_runner_images.apply_async(expires=10).get(timeout=3) or {}
        return "online", OK, images
    except Exception:
        logger.exception("System status: worker checks failed")
        return UNKNOWN, UNKNOWN, {}


def get_system_status():
    worker, docker_status, images = _worker_checks()
    return {
        "ai_provider": settings.AI_PROVIDER or "",
        "ai_model": settings.AI_MODEL or "",
        "ai_enabled_env": bool(settings.AI_ENABLED),
        "ai_key_configured": bool(settings.AI_API_KEY),  # Yes / no only, never the key.
        "email_host": settings.EMAIL_HOST,
        "email_port": settings.EMAIL_PORT,
        "worker": worker,
        "docker": docker_status,
        "images": sorted(images.items()),
        "version": getattr(settings, "APP_VERSION", ""),
        "commit": getattr(settings, "APP_COMMIT", ""),
    }

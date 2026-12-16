# Load the Celery app whenever Django starts, so tasks and
# @shared_task use this app.
from .celery import app as celery_app

__all__ = ("celery_app",)

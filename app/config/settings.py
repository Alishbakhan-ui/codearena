"""
Django settings for CodeArena.

Every value that changes between environments or is secret comes from
environment variables (see .env.example in the repo root).
"""
from pathlib import Path

import environ
from django.contrib.messages import constants as message_constants

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
)

# --- Core ---------------------------------------------------------------
# No default: the app refuses to start without a secret key.
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")

# Public address of the site, used to build links inside emails.
SITE_URL = env("SITE_URL", default="http://localhost:8000").rstrip("/")

INSTALLED_APPS = [
    # Django's admin, with our locked-down admin site (see config/admin.py).
    "config.apps.CodeArenaAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "accounts",
    "notifications",
    "dashboard",
    "problems",
    "judge",
    "attempts",  # The student side: joining tests, attempts, autosave.
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves static files (including Django admin CSS) from gunicorn.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
            # Date/time filters in every template (core/templatetags/datetimes.py).
            "builtins": ["core.templatetags.datetimes"],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database -------------------------------------------------------------
DATABASES = {"default": env.db("DATABASE_URL")}

# --- Redis: cache and Celery ------------------------------------------------
REDIS_URL = env("REDIS_URL")

# The cache holds the login lockout counters (see accounts/lockout.py).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "codearena",
    }
}

# Rate limit for "Run" (judge/ratelimit.py, counted in the cache above):
# per user, at most this many runs per minute and per hour. Submit is not
# limited by this (it has the per-problem submission limit of the test).
RUN_RATE_LIMIT_PER_MINUTE = env.int("RUN_RATE_LIMIT_PER_MINUTE", default=10)
RUN_RATE_LIMIT_PER_HOUR = env.int("RUN_RATE_LIMIT_PER_HOUR", default=30)

CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_WORKER_CONCURRENCY = env.int("CELERY_CONCURRENCY", default=2)
CELERY_TIMEZONE = "Asia/Karachi"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
# Judging tasks are long: each worker process takes one task at a time
# instead of reserving several (which would make others wait behind it).
CELERY_WORKER_PREFETCH_MULTIPLIER = 1

# --- Auth -----------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "/login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Password reset and invitation links stay valid for 3 days.
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24 * 3

# --- Sessions and cookies -------------------------------------------------
SESSION_COOKIE_HTTPONLY = True  # JavaScript cannot read the session cookie.
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12  # Log users out after 12 hours.
# Send cookies only over HTTPS. Keep False for local http://localhost.
SESSION_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=False)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE

# --- Internationalisation -------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Karachi"
USE_I18N = True
USE_TZ = True
# 12-hour times with AM/PM ("30 Dec 2026, 11:30 PM"), also in Django admin.
# Same formats as core/timefmt.py, which templates and emails use.
FORMAT_MODULE_PATH = ["config.formats"]

# --- Static and media files -----------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Project-wide CSS and JS (app/static/), used by base.html.
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Compressed files with a content hash in the name, so browsers can cache them.
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Email (Mailpit in development) ---------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="mailpit")
EMAIL_PORT = env.int("EMAIL_PORT", default=1025)
EMAIL_TIMEOUT = 10  # Seconds, so a stuck mail server cannot hang a worker.
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@codearena.local")

# --- Messages: map Django's "error" level to Bootstrap's "danger" class ----
MESSAGE_TAGS = {message_constants.ERROR: "danger"}

# --- Security headers -----------------------------------------------------
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
# A friendly "This page expired" page instead of Django's technical CSRF page.
CSRF_FAILURE_VIEW = "core.views.csrf_failure"

# --- AI features (used in later tasks) ------------------------------------
AI_ENABLED = env.bool("AI_ENABLED", default=False)
AI_PROVIDER = env("AI_PROVIDER", default="")
AI_API_KEY = env("AI_API_KEY", default="")
AI_MODEL = env("AI_MODEL", default="")
# Task 6 (judge/ai_judge/client.py): an OpenAI-compatible chat-completions API.
# AI_PROVIDER is groq, xai or openai; AI_BASE_URL overrides the provider's address.
AI_BASE_URL = env("AI_BASE_URL", default="")
AI_TIMEOUT_SECONDS = env.int("AI_TIMEOUT_SECONDS", default=30)
AI_PROMPT_VERSION = env("AI_PROMPT_VERSION", default="v3")

# --- Version (shown on /manage/settings/; optional) -----------------------
APP_VERSION = env("APP_VERSION", default="")
APP_COMMIT = env("APP_COMMIT", default="")

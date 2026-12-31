"""
Reading the platform settings (core.models.PlatformSettings) from anywhere.

    from core.platform import get_platform_settings, is_language_enabled
    if not is_language_enabled("c"): ...

The row is cached in this process for CACHE_SECONDS, so busy pages do not
query it every time; saving it on /manage/settings/ clears this process's
copy at once (other web/worker processes see the change within a few seconds).
Reading never creates the row: until the admin saves the settings page, the
model defaults are used and the Run rate limit comes from .env, as before.
"""
import time

from django.conf import settings

from problems.constants import LANGUAGES, Language

from .models import PlatformSettings

CACHE_SECONDS = 5

_cache = {"value": None, "expires": 0.0}

LANGUAGE_DISABLED_MESSAGE = "{name} is turned off on this platform. Choose another language."


def clear_platform_settings_cache():
    _cache["value"] = None
    _cache["expires"] = 0.0


def get_platform_settings():
    """The saved settings, or an unsaved PlatformSettings with the defaults. Never raises DoesNotExist."""
    now = time.monotonic()
    if _cache["value"] is not None and now < _cache["expires"]:
        return _cache["value"]
    value = PlatformSettings.objects.filter(pk=PlatformSettings.SINGLETON_PK).first()
    if value is None:
        value = PlatformSettings()
        value.saved = False
    else:
        value.saved = True
    _cache["value"] = value
    _cache["expires"] = now + CACHE_SECONDS
    return value


def load_platform_settings_for_edit():
    """The settings row for the settings page, created with the defaults if it does not exist yet."""
    value, _ = PlatformSettings.objects.get_or_create(pk=PlatformSettings.SINGLETON_PK)
    return value


def enabled_languages():
    """The enabled language codes, in the order of LANGUAGES."""
    enabled = set(get_platform_settings().enabled_languages or [])
    return [code for code in Language.values if code in enabled]


def is_language_enabled(language):
    return language in enabled_languages()


def language_disabled_message(language):
    return LANGUAGE_DISABLED_MESSAGE.format(name=dict(LANGUAGES).get(language, language))


def enabled_language_choices(keep=()):
    """
    [(code, name), ...] for a language field: the enabled languages, plus the
    codes in keep (values a saved object already has), marked "(turned off)",
    so editing an existing problem or test never silently changes its data.
    """
    enabled = enabled_languages()
    return [
        (code, name if code in enabled else f"{name} (turned off)")
        for code, name in LANGUAGES
        if code in enabled or code in keep
    ]


def run_rate_limits():
    """(per minute, per hour) for judge/ratelimit.py: the saved settings, else the .env values."""
    value = get_platform_settings()
    if not value.saved:
        return (
            int(getattr(settings, "RUN_RATE_LIMIT_PER_MINUTE", 10)),
            int(getattr(settings, "RUN_RATE_LIMIT_PER_HOUR", 30)),
        )
    return value.run_rate_limit_per_minute, value.run_rate_limit_per_hour


def is_ai_judge_enabled():
    """
    Is the AI judge switched on by the admin? (Task 6 uses this.) Only the
    admin's switch on /manage/settings/; the AI judge must also check that an
    API key is configured in .env (settings.AI_API_KEY) before calling it.
    """
    return bool(get_platform_settings().ai_judge_enabled)


def ai_feedback_default():
    """Pre-filled "show AI feedback to students" value for NEW tests."""
    return bool(get_platform_settings().ai_feedback_to_students_default)


def problem_form_defaults():
    value = get_platform_settings()
    return {"time_limit_ms": value.default_time_limit_ms, "memory_limit_mb": value.default_memory_limit_mb}


def exam_form_defaults():
    value = get_platform_settings()
    return {"max_submissions_per_problem": value.default_max_submissions, "allowed_languages": enabled_languages()}

"""
A small client for OpenAI-compatible chat-completions APIs (Groq, xAI, OpenAI).
Used by the AI judge (judge/ai_review.py) and the AI test case helper
(judge/ai_testcases.py).

It uses urllib from the standard library, like evaluate.py: requests is not in
requirements.txt and no new packages are added.

Configuration comes ONLY from the environment (.env -> config/settings.py):
    AI_PROVIDER         groq | xai | openai
    AI_API_KEY          the secret key
    AI_MODEL            the model name at that provider
    AI_BASE_URL         optional, overrides the provider's address
    AI_TIMEOUT_SECONDS  default 30
    AI_PROMPT_VERSION   default v3 (judge/ai_judge/prompts.py)

SECURITY
- The API key is only ever put in the Authorization header of the request.
  It is never logged, saved, put in an AIError message or shown on a page.
  AIConfig hides it from repr(), so it cannot appear in a log line by accident.
- Request headers are never logged. AIError messages are short fixed texts
  (an HTTP status code at most), so they are safe to store and show to teachers.
"""
import json
import logging
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from django.conf import settings

from .prompts import VERSION

logger = logging.getLogger(__name__)

PROVIDER_BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "xai": "https://api.x.ai/v1",
    "openai": "https://api.openai.com/v1",
}
DEFAULT_TIMEOUT_SECONDS = 30
MAX_OUTPUT_TOKENS = 1500  # Same limit as evaluate.py; a review is well under it.
MAX_RESPONSE_BYTES = 1_000_000  # A bigger answer is refused (and never stored).
# Groq's Cloudflare protection answers 403 to urllib's default "Python-urllib/3.x" User-Agent.
USER_AGENT = "CodeArena/1.0"


class AIError(Exception):
    """
    The AI call failed. retryable: a timeout, a network error, HTTP 429 or a
    5xx, which are worth trying again. The message never contains secrets.
    """

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class AIConfig:
    provider: str
    api_key: str = field(repr=False)  # Never in repr(), logs or tracebacks.
    model: str = ""
    base_url: str = ""
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    prompt_version: str = VERSION


def _timeout_seconds(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS
    return number if 0 < number <= 300 else DEFAULT_TIMEOUT_SECONDS


def get_config():
    """The AI settings from the environment, read fresh each time (cheap)."""
    provider = (getattr(settings, "AI_PROVIDER", "") or "").strip().lower()
    base_url = (getattr(settings, "AI_BASE_URL", "") or "").strip().rstrip("/")
    return AIConfig(
        provider=provider,
        api_key=(getattr(settings, "AI_API_KEY", "") or "").strip(),
        model=(getattr(settings, "AI_MODEL", "") or "").strip(),
        base_url=base_url or PROVIDER_BASE_URLS.get(provider, ""),
        timeout=_timeout_seconds(getattr(settings, "AI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)),
        prompt_version=(getattr(settings, "AI_PROMPT_VERSION", "") or VERSION).strip(),
    )


def is_ai_configured(config=None):
    """
    True only when a provider, an API key and a model are all set (and the
    provider is one we know, or AI_BASE_URL gives its address).
    """
    config = config or get_config()
    return bool(config.provider and config.api_key and config.model and config.base_url)


def ai_status():
    """For /manage/settings/: yes/no and the prompt version only. Never the key."""
    from .review import is_safe_prompt_version

    config = get_config()
    return {
        "configured": is_ai_configured(config),
        "prompt_version": config.prompt_version,
        "prompt_version_usable": is_safe_prompt_version(config.prompt_version),
    }


def chat(messages, config=None, max_tokens=MAX_OUTPUT_TOKENS, json_mode=True):
    """
    Send chat messages ([{"role": ..., "content": ...}]) and return the
    model's text answer. Temperature 0, limited output tokens and (json_mode)
    the JSON response format, which Groq, xAI and OpenAI all support.
    Raises AIError on any failure.
    """
    config = config or get_config()
    if not is_ai_configured(config):
        raise AIError("The AI provider is not configured (AI_PROVIDER, AI_API_KEY and AI_MODEL in .env).")

    body = {"model": config.model, "messages": messages, "temperature": 0, "max_tokens": max_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    request = urllib.request.Request(
        f"{config.base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {config.api_key}",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        status = error.code
        try:
            error.close()
        except Exception:  # Closing the error body must never hide the real failure.
            pass
        logger.warning("AI request failed: HTTP %s from %s", status, config.provider)
        # "from None": the original exception (and its request object) is not chained into logs.
        raise AIError(f"The AI provider answered with HTTP {status}.",
                      retryable=status == 429 or status >= 500) from None
    except (socket.timeout, TimeoutError):
        logger.warning("AI request timed out after %s s (%s)", config.timeout, config.provider)
        raise AIError("The AI provider did not answer in time.", retryable=True) from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, (socket.timeout, TimeoutError)):
            logger.warning("AI request timed out after %s s (%s)", config.timeout, config.provider)
            raise AIError("The AI provider did not answer in time.", retryable=True) from None
        logger.warning("AI request failed: network error (%s)", config.provider)
        raise AIError("Could not reach the AI provider (network error).", retryable=True) from None
    except OSError:
        logger.warning("AI request failed: connection error (%s)", config.provider)
        raise AIError("Could not reach the AI provider (network error).", retryable=True) from None

    if len(raw) > MAX_RESPONSE_BYTES:
        raise AIError("The AI provider's answer was too long.")
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise AIError("The AI provider sent an answer in an unexpected format.") from None
    if not isinstance(content, str) or not content.strip():
        raise AIError("The AI provider sent an empty answer.")
    return content

"""
Date and time filters, available in EVERY template (registered as a builtin in
config/settings.py, so no {% load %} is needed and none can be forgotten).

    {{ exam.opens_at|ca_datetime }}            30 Dec 2026, 11:30 PM
    {{ event.created_at|ca_datetime:"seconds" }} 30 Dec 2026, 11:30:05 PM
    {{ exam.opens_at|ca_datetime:"weekday" }}  Wed 30 Dec 2026, 11:30 PM
    {{ exam.closes_at|ca_time }}               11:30 PM
    {{ submission.created_at|ca_time:"seconds" }} 11:30:05 PM

All in Pakistan time. The formats live in core/timefmt.py.
"""
from django import template

from core.timefmt import format_datetime, format_time

register = template.Library()


def _options(arg):
    return {part.strip() for part in str(arg or "").split(",") if part.strip()}


@register.filter
def ca_datetime(value, arg=""):
    options = _options(arg)
    return format_datetime(value, seconds="seconds" in options, weekday="weekday" in options)


@register.filter
def ca_time(value, arg=""):
    return format_time(value, seconds="seconds" in _options(arg))

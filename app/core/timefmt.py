"""
The ONE place that decides how dates and times look (task: UI polish).

    format_datetime(moment)                -> "30 Dec 2026, 11:30 PM"
    format_datetime(moment, seconds=True)  -> "30 Dec 2026, 11:30:05 PM"
    format_datetime(moment, weekday=True)  -> "Wed 30 Dec 2026, 11:30 PM"
    format_time(moment)                    -> "11:30 PM"

Always in Pakistan time (settings.TIME_ZONE, Asia/Karachi), 12-hour clock with
AM/PM. Used by the template filters in core/templatetags/datetimes.py (pages)
and by the Python code that builds messages and emails. Django admin uses the
same formats through config/formats/en/formats.py.

CSV downloads keep sortable 24-hour times (spreadsheets need them).
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from django.utils.dateformat import format as django_format

DATE_FORMAT = "j M Y"
TIME_FORMAT = "g:i A"
TIME_SECONDS_FORMAT = "g:i:s A"
DATETIME_FORMAT = f"{DATE_FORMAT}, {TIME_FORMAT}"
DATETIME_SECONDS_FORMAT = f"{DATE_FORMAT}, {TIME_SECONDS_FORMAT}"


def local_zone():
    return ZoneInfo(settings.TIME_ZONE)


def to_local(moment):
    """An aware datetime in Pakistan time. Naive datetimes and dates are returned as they are."""
    if isinstance(moment, datetime) and timezone.is_aware(moment):
        return timezone.localtime(moment, local_zone())
    return moment


def format_datetime(moment, seconds=False, weekday=False):
    """ "30 Dec 2026, 11:30 PM" (see the module docstring). "" for None or a value that is not a date."""
    if moment is None or moment == "":
        return ""
    if isinstance(moment, datetime):
        pattern = DATETIME_SECONDS_FORMAT if seconds else DATETIME_FORMAT
    elif isinstance(moment, date):
        pattern = DATE_FORMAT
    else:
        return ""
    if weekday:
        pattern = "D " + pattern
    return django_format(to_local(moment), pattern)


def format_time(moment, seconds=False):
    """ "11:30 PM". "" for None or a value that is not a datetime."""
    if not isinstance(moment, datetime):
        return ""
    return django_format(to_local(moment), TIME_SECONDS_FORMAT if seconds else TIME_FORMAT)

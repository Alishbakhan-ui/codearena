"""
English date formats for Django itself (Django admin, {{ value }} of a date
without a filter). Same look as core/timefmt.py: "30 Dec 2026, 11:30 PM".
Only the display formats are set here; the input formats stay Django's.
"""
DATE_FORMAT = "j M Y"
TIME_FORMAT = "g:i A"
DATETIME_FORMAT = "j M Y, g:i A"
SHORT_DATE_FORMAT = "j M Y"
SHORT_DATETIME_FORMAT = "j M Y, g:i A"

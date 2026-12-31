"""Small helpers for the page layout: initials circles and the active sidebar item."""
from django import template

register = template.Library()

# Number of avatar colours defined in static/css/codearena.css (.ca-avatar-0 ... -4).
AVATAR_TONES = 5

# URL name prefixes (or full names) -> sidebar section.
NAV_SECTIONS = [
    ("dashboard", ("manage_home", "teacher_home", "student_home")),
    ("import", ("user_import",)),  # Before "users": user_import* would match "user_" too.
    ("users", ("user_",)),
    ("settings", ("manage_settings",)),
    ("admin_submissions", ("manage_submission",)),
    ("audit", ("manage_audit",)),
    ("problems", ("problem_", "test_case_", "starter_code_", "reference_solution_", "try_code",
                  "teacher_submission_")),
    ("tests", ("exam_",)),
    ("join", ("student_join",)),
    ("my_tests", ("student_test", "student_solve", "student_submission")),
]

SECTION_TITLES = {
    "dashboard": "Dashboard", "users": "Users", "problems": "Problems", "tests": "Tests",
    "join": "Join a test", "my_tests": "My tests",
    "import": "Import students", "settings": "Settings", "admin_submissions": "Submissions", "audit": "Audit log",
}


@register.filter
def initials(person):
    """ "Test Teacher" -> "TT". Falls back to the first letter of the email."""
    if person is None:
        return "?"
    first = (getattr(person, "first_name", "") or "").strip()
    last = (getattr(person, "last_name", "") or "").strip()
    if first or last:
        return ((first[:1] + last[:1]) or first[:2]).upper()
    email = getattr(person, "email", "") or str(person)
    return email[:1].upper() or "?"


@register.filter
def avatar_tone(person):
    """A stable colour number (0-4) for a person's initials circle."""
    pk = getattr(person, "pk", None)
    return pk % AVATAR_TONES if isinstance(pk, int) else 0


@register.filter
def nav_section(url_name):
    """The sidebar section a URL name belongs to ("" if none)."""
    for section, prefixes in NAV_SECTIONS:
        if url_name and url_name.startswith(prefixes):
            return section
    return ""


@register.filter
def section_title(section):
    return SECTION_TITLES.get(section, "CodeArena")

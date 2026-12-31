"""
Importing students from a CSV file (/manage/users/import/).

    name,email
    Ali Khan,ali@example.com

1. read_csv_rows(): bytes -> [(line, name, email)]. Checks the size, the
   encoding (UTF-8, with or without BOM), the header and the row limit.
   Raises ImportFileError with a message for the admin.
2. check_rows(): pure function. Gives every row a status: "create",
   "exists" (skipped) or "error" (with the reason).
3. create_students(): creates the "create" rows as students, like the
   admin's "Create user" form: an unusable password until they set one with
   the welcome (invitation) link, which is queued for each new student.

The preview is kept in the session (server side), so the confirm step can
never import rows the admin did not see, whatever the browser sends.
"""
import csv
import io
import logging
from dataclasses import asdict, dataclass

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction

from accounts.emails import send_welcome_email
from accounts.models import User

logger = logging.getLogger(__name__)

MAX_IMPORT_BYTES = 1024 * 1024  # 1 MB
MAX_IMPORT_ROWS = 500
MAX_NAME_PART = 150  # User.first_name / last_name max_length.
MAX_EMAIL = 254
# Cells are cut to this length when read, so one huge cell cannot bloat the
# session or the preview page. Still longer than the limits above, so a cut
# value is reported as "too long" / "invalid", never imported.
MAX_CELL_CHARS = 400

CREATE, EXISTS, ERROR = "create", "exists", "error"


class ImportFileError(ValueError):
    """The whole file is refused. The message is shown to the admin."""


@dataclass
class ImportRow:
    line: int
    name: str
    email: str
    status: str = CREATE
    reason: str = ""

    @property
    def first_name(self):
        return split_name(self.name)[0]

    @property
    def last_name(self):
        return split_name(self.name)[1]

    def to_dict(self):
        return asdict(self)


def split_name(name):
    """ "Ali Raza Khan" -> ("Ali", "Raza Khan"): the first word is the first name."""
    parts = name.split()
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def read_csv_rows(data):
    """[(line number, name, email), ...] from the uploaded bytes. Raises ImportFileError."""
    if len(data) > MAX_IMPORT_BYTES:
        raise ImportFileError("The file is too large (at most 1 MB).")
    try:
        text = data.decode("utf-8-sig")  # Removes the BOM that Excel adds.
    except UnicodeDecodeError:
        raise ImportFileError('The file is not UTF-8 text. In Excel, use "Save as" and choose "CSV UTF-8".')

    reader = csv.reader(io.StringIO(text, newline=""))
    rows = []
    try:
        header = next(reader, None)
        if header is None:
            raise ImportFileError("The file is empty.")
        columns = [cell.strip().lower() for cell in header]
        if "name" not in columns or "email" not in columns:
            raise ImportFileError('The first row must be the header "name,email".')
        name_at, email_at = columns.index("name"), columns.index("email")

        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # Blank lines are ignored.
            if len(rows) >= MAX_IMPORT_ROWS:
                raise ImportFileError(f"Too many rows: at most {MAX_IMPORT_ROWS} students per file.")
            name = cells[name_at].strip()[:MAX_CELL_CHARS] if name_at < len(cells) else ""
            email = cells[email_at].strip()[:MAX_CELL_CHARS] if email_at < len(cells) else ""
            rows.append((reader.line_num, name, email))
    except csv.Error as error:
        raise ImportFileError(f"The file is not a valid CSV file (line {reader.line_num}: {error}).")
    if not rows:
        raise ImportFileError("The file has a header but no students.")
    return rows


def _row_errors(name, email):
    errors = []
    if not name:
        errors.append("Name is empty")
    else:
        first, last = split_name(name)
        if len(first) > MAX_NAME_PART or len(last) > MAX_NAME_PART:
            errors.append("Name is too long")
    if not email:
        errors.append("Email is empty")
    else:
        try:
            if len(email) > MAX_EMAIL:
                raise ValidationError("too long")
            validate_email(email)
        except ValidationError:
            errors.append("Invalid email address")
    return errors


def check_rows(raw_rows, existing_emails):
    """
    Pure: [(line, name, email)] + the emails that already have an account
    -> [ImportRow]. The first row with an email wins; later rows with the
    same email are errors ("duplicate inside the file").
    """
    existing = {email.lower() for email in existing_emails}
    first_line = {}
    result = []
    for line, name, email in raw_rows:
        email = email.lower()
        row = ImportRow(line=line, name=name, email=email)
        errors = _row_errors(name, email)
        if errors:
            row.status, row.reason = ERROR, "; ".join(errors)
        elif email in first_line:
            row.status, row.reason = ERROR, f"Duplicate: the same email is on line {first_line[email]}"
        elif email in existing:
            row.status, row.reason = EXISTS, "Already has an account (skipped)"
        if not errors and email not in first_line:
            first_line[email] = line
        result.append(row)
    return result


def preview_rows(raw_rows):
    """check_rows() with the existing accounts looked up in the database."""
    emails = [email.lower() for _, _, email in raw_rows if email]
    existing = User.objects.filter(email__in=emails).values_list("email", flat=True)
    return check_rows(raw_rows, existing)


def create_students(rows):
    """
    Create every "create" row as a student and queue their welcome email.
    Rows whose email got an account since the preview are skipped.
    Returns (created users, number skipped now).
    """
    created, skipped = [], 0
    with transaction.atomic():
        for row in rows:
            if row.status != CREATE:
                continue
            user = User(
                email=row.email, first_name=row.first_name, last_name=row.last_name,
                role=User.Role.STUDENT, is_email_verified=False,
            )
            user.set_unusable_password()  # Like admin-created accounts: they set it from the email.
            try:
                with transaction.atomic():  # A savepoint: one failed row does not undo the others.
                    if User.objects.filter(email=row.email).exists():
                        skipped += 1
                        continue
                    user.save()
            except IntegrityError:
                skipped += 1
                continue
            created.append(user)
        transaction.on_commit(lambda: _send_welcome_emails(created))
    return created, skipped


def _send_welcome_emails(users):
    for user in users:
        try:
            send_welcome_email(user)  # Queued; never blocks or fails the import.
        except Exception:
            logger.exception("Could not queue the welcome email for %s", user.pk)

"""
Fill an empty database with sample data, so a teacher or grader can log in and
try everything straight away.

    docker compose exec web python manage.py seed              # everything
    docker compose exec web python manage.py seed --essentials # only the admin

Safe to run more than once: every object is looked up first (by email, slug or
title), so a second run changes nothing and creates no duplicates.

No passwords are stored in the code. The admin password comes from
ADMIN_PASSWORD and the password of the demo teachers and students comes from
SEED_USER_PASSWORD, both set in .env.
"""
import json
import os
from datetime import timedelta
from pathlib import Path

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from judge.constants import Verdict
from judge.models import Submission, TestResult
from problems.models import Exam, ExamProblem, Problem, ReferenceSolution, StarterCode, TestCase

PLACEHOLDER_PASSWORD = "change-me"  # The value in .env.example.
DATA_FILE = Path(__file__).resolve().parents[2] / "seed_data" / "problems.json"

TEACHERS = [("teacher1@codearena.local", "Sara", "Ahmed"), ("teacher2@codearena.local", "Bilal", "Raza")]
STUDENT_COUNT = 10
EXAM_TITLE = "Sample Test: Programming Basics"

# (student number, problem slug, how many of the 10 tests pass, language)
SAMPLE_SUBMISSIONS = [
    (1, "sum-of-two", 10, "python"),
    (1, "even-or-odd", 10, "python"),
    (2, "sum-of-two", 10, "python"),
    (2, "reverse-string", 6, "python"),
    (3, "prime-check", 7, "cpp"),
]
SOLUTIONS = {
    "sum-of-two": "a, b = map(int, input().split())\nprint(a + b)\n",
    "even-or-odd": "n = int(input())\nprint('EVEN' if n % 2 == 0 else 'ODD')\n",
    "reverse-string": "s = input().strip()\nprint(s[::-1])\n",
    "prime-check": "#include <bits/stdc++.h>\nusing namespace std;\nint main() {\n    long long n;\n    cin >> n;\n"
                   "    bool ok = n >= 2;\n    for (long long i = 2; i * i <= n && ok; i += 1) if (n % i == 0) ok = false;\n"
                   "    cout << (ok ? \"PRIME\" : \"NOT PRIME\") << endl;\n}\n",
}


class Command(BaseCommand):
    help = "Create sample data (admin, teachers, students, problems, one test, sample submissions). Safe to run twice."

    def add_arguments(self, parser):
        parser.add_argument("--essentials", action="store_true", help="Create only the admin account.")

    def handle(self, *args, **options):
        # The admin comes from ADMIN_EMAIL / ADMIN_PASSWORD (it already skips an existing admin).
        call_command("ensure_admin", stdout=self.stdout)
        if options["essentials"]:
            return

        password = os.environ.get("SEED_USER_PASSWORD", "")
        self._check_password(password)
        if not DATA_FILE.exists():
            raise CommandError(f"Missing {DATA_FILE}. Run seed_problems.py to create it.")

        with transaction.atomic():
            teachers = [self._user(email, "teacher", first, last, password) for email, first, last in TEACHERS]
            students = [
                self._user(f"student{n:02d}@codearena.local", "student", "Student", f"{n:02d}", password)
                for n in range(1, STUDENT_COUNT + 1)
            ]
            problems = self._problems(teachers[0])
            exam = self._exam(teachers[0], problems, students)
            self._submissions(students, problems, exam)

        self.stdout.write(self.style.SUCCESS("Seed finished."))
        self.stdout.write(
            f"Teachers: {', '.join(e for e, _, _ in TEACHERS)}\n"
            f"Students: student01@codearena.local ... student{STUDENT_COUNT:02d}@codearena.local\n"
            f"Password for teachers and students: the value of SEED_USER_PASSWORD in your .env\n"
            f"Test '{exam.title}' access code: {exam.access_code}"
        )

    # --- helpers ---------------------------------------------------------------

    def _check_password(self, password):
        if not password:
            raise CommandError("SEED_USER_PASSWORD is empty. Set it in your .env file (see .env.example).")
        if password == PLACEHOLDER_PASSWORD:
            raise CommandError("SEED_USER_PASSWORD is still the placeholder from .env.example. Choose a real password.")
        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError("SEED_USER_PASSWORD is too weak: " + " ".join(error.messages))

    def _user(self, email, role, first_name, last_name, password):
        user, created = User.objects.get_or_create(
            email=email,
            defaults={"role": role, "first_name": first_name, "last_name": last_name, "is_email_verified": True},
        )
        if created:
            user.set_password(password)
            user.save()
        return user

    def _problems(self, creator):
        """Create or update the problems, starter codes, reference solutions and test cases."""
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        problems = {}
        now = timezone.now()
        for item in data:
            problem, _ = Problem.objects.update_or_create(
                slug=item["slug"],
                defaults={
                    "title": item["title"],
                    "statement": item["statement"],
                    "difficulty": item["difficulty"],
                    "tags": "basics",
                    "status": Problem.Status.PUBLISHED,
                    # The reference solution was run on every test case when problems.json was built.
                    "reference_check_status": Problem.ReferenceCheckStatus.PASSED,
                    "reference_check_report": {"message": "Checked when the seed data was built."},
                    "reference_checked_at": now,
                    "created_by": creator,
                },
            )
            for language, code in item["starter_code"].items():
                StarterCode.objects.update_or_create(problem=problem, language=language, defaults={"code": code})
            ref = item["reference_solution"]
            ReferenceSolution.objects.update_or_create(
                problem=problem, defaults={"language": ref["language"], "code": ref["code"]}
            )
            # Test cases are matched by position, so a second run updates them in place
            # (and never duplicates or deletes rows that submissions point to).
            for order, case in enumerate(item["test_cases"], start=1):
                TestCase.objects.update_or_create(
                    problem=problem,
                    order=order,
                    defaults={
                        "input_data": case["input"],
                        "expected_output": case["expected_output"],
                        "is_hidden": not case["is_public"],
                    },
                )
            problems[problem.slug] = problem
        return problems

    def _exam(self, creator, problems, students):
        now = timezone.now()
        exam, created = Exam.objects.get_or_create(
            title=EXAM_TITLE,
            defaults={
                "description": "A sample test with the seed problems. Join it with the access code.",
                "opens_at": now - timedelta(days=1),
                "closes_at": now + timedelta(days=365),
                "duration_minutes": 90,
                "is_published": True,  # So seeded students can join it right away.
                "created_by": creator,
            },
        )
        for order, problem in enumerate(problems.values(), start=1):
            ExamProblem.objects.get_or_create(exam=exam, problem=problem, defaults={"order": order})
        if created:
            exam.assigned_students.set(students)
        return exam

    def _submissions(self, students, problems, exam):
        for number, slug, passing, language in SAMPLE_SUBMISSIONS:
            user = students[number - 1]
            problem = problems[slug]
            code = SOLUTIONS[slug]
            submission, created = Submission.objects.get_or_create(
                user=user,
                problem=problem,
                exam=exam,
                code=code,
                defaults={"language": language, "kind": Submission.Kind.SUBMIT},
            )
            if not created:
                continue
            tests = list(problem.test_cases.all())
            passed = min(passing, len(tests))
            for index, test in enumerate(tests):
                ok = index < passed
                TestResult.objects.create(
                    submission=submission,
                    test_case=test,
                    is_hidden=test.is_hidden,
                    verdict=Verdict.ACCEPTED if ok else Verdict.WRONG_ANSWER,
                    time_ms=20,
                    exit_code=0,
                    actual_output=test.expected_output if ok else "",
                )
            now = timezone.now()
            submission.status = Submission.Status.FINISHED
            submission.verdict = Verdict.ACCEPTED if passed == len(tests) else Verdict.WRONG_ANSWER
            submission.passed_count = passed
            submission.total_count = len(tests)
            submission.max_time_ms = 20
            submission.test_score = round(passed / len(tests) * problem.marks, 2)
            submission.started_at = now
            submission.finished_at = now
            submission.save()

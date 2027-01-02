"""Shared fixtures for the CodeArena tests."""
from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import User
from problems.models import Exam, Problem, ReferenceSolution, TestCase

PASSWORD = "Test-Pass-12345!"

# Unique strings, so a test can look for them in a page or response.
HIDDEN_INPUT = "HIDDEN_INPUT_9f3a77c2"
HIDDEN_OUTPUT = "HIDDEN_OUTPUT_7c1d55e0"
PUBLIC_INPUT = "PUBLIC_INPUT_1b2c3d"
PUBLIC_OUTPUT = "PUBLIC_OUTPUT_4e5f6a"


def make_user(email, role):
    return User.objects.create_user(email=email, password=PASSWORD, role=role, is_email_verified=True)


@pytest.fixture
def admin(db):
    return make_user("admin@test.local", User.Role.ADMIN)


@pytest.fixture
def teacher(db):
    return make_user("teacher@test.local", User.Role.TEACHER)


@pytest.fixture
def other_teacher(db):
    return make_user("teacher2@test.local", User.Role.TEACHER)


@pytest.fixture
def student(db):
    return make_user("student@test.local", User.Role.STUDENT)


@pytest.fixture
def other_student(db):
    return make_user("student2@test.local", User.Role.STUDENT)


@pytest.fixture
def problem(db, teacher):
    """A published problem: 2 public and 8 hidden test cases (one hidden case has known strings)."""
    problem = Problem.objects.create(
        title="Echo",
        slug="echo",
        statement="Print the input.",
        status=Problem.Status.PUBLISHED,
        reference_check_status=Problem.ReferenceCheckStatus.PASSED,
        created_by=teacher,
    )
    ReferenceSolution.objects.create(problem=problem, language="python", code="print(input())")
    for order in range(1, 3):
        TestCase.objects.create(
            problem=problem, order=order, is_hidden=False,
            input_data=f"{PUBLIC_INPUT}_{order}", expected_output=f"{PUBLIC_OUTPUT}_{order}",
        )
    for order in range(3, 11):
        TestCase.objects.create(
            problem=problem, order=order, is_hidden=True,
            input_data=f"{HIDDEN_INPUT}_{order}", expected_output=f"{HIDDEN_OUTPUT}_{order}",
        )
    return problem


@pytest.fixture
def exam(db, teacher, problem, student):
    from problems.models import ExamProblem

    now = timezone.now()
    # New tests default to "Verdict only" during the test; the shared fixture keeps
    # "Full results", the setting the existing tests were written for.
    exam = Exam.objects.create(
        title="Test exam", opens_at=now - timedelta(days=1),
        closes_at=now + timedelta(days=1), created_by=teacher,
        during_test_feedback=Exam.DuringTestFeedback.FULL,
    )
    ExamProblem.objects.create(exam=exam, problem=problem, order=1)
    exam.assigned_students.add(student)
    return exam


@pytest.fixture
def login(client):
    """login(user) logs the test client in as that user and returns the client."""

    def _login(user):
        client.force_login(user)
        return client

    return _login

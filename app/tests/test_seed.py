"""The seed command: right counts, safe to run twice, no hard-coded passwords."""
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from accounts.models import User
from judge.models import Submission
from problems.models import Exam, Problem, ReferenceSolution, StarterCode
from problems.models import TestCase as Case

SEED_PASSWORD = "Seed-Demo-Pass-2026!"


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "admin@test.local")
    monkeypatch.setenv("ADMIN_PASSWORD", "Admin-Demo-Pass-2026!")
    monkeypatch.setenv("SEED_USER_PASSWORD", SEED_PASSWORD)


def counts():
    return {
        "admins": User.objects.filter(role="admin").count(),
        "teachers": User.objects.filter(role="teacher").count(),
        "students": User.objects.filter(role="student").count(),
        "problems": Problem.objects.count(),
        "starters": StarterCode.objects.count(),
        "references": ReferenceSolution.objects.count(),
        "public": Case.objects.filter(is_hidden=False).count(),
        "hidden": Case.objects.filter(is_hidden=True).count(),
        "exams": Exam.objects.count(),
        "submissions": Submission.objects.count(),
    }


def test_seed_creates_the_expected_data(db):
    call_command("seed")
    data = counts()
    assert data["admins"] == 1
    assert data["teachers"] == 2
    assert data["students"] == 10
    assert data["problems"] == 10
    assert data["starters"] == 30  # python, c and cpp for each problem
    assert data["references"] == 10
    assert data["public"] == 20 and data["hidden"] == 80  # 2 + 8 per problem
    assert data["exams"] == 1
    assert data["submissions"] > 0


def test_seed_twice_gives_the_same_counts(db):
    call_command("seed")
    first = counts()
    code = Exam.objects.get().access_code
    call_command("seed")
    assert counts() == first
    assert Exam.objects.get().access_code == code


def test_seeded_problems_can_be_published(db):
    call_command("seed")
    for problem in Problem.objects.all():
        assert problem.status == Problem.Status.PUBLISHED
        assert problem.publish_blockers() == [], problem.slug


def test_every_problem_has_two_public_and_eight_hidden_cases(db):
    call_command("seed")
    for problem in Problem.objects.all():
        assert problem.count_test_cases() == (2, 8), problem.slug


def test_seeded_users_log_in_with_the_env_password_and_it_is_hashed(db):
    call_command("seed")
    student = User.objects.get(email="student01@codearena.local")
    assert student.password != SEED_PASSWORD
    assert student.check_password(SEED_PASSWORD)
    assert student.is_email_verified


def test_essentials_creates_only_the_admin(db):
    call_command("seed", "--essentials")
    assert counts()["admins"] == 1
    assert counts()["teachers"] == counts()["students"] == counts()["problems"] == 0


def test_seed_refuses_a_missing_or_placeholder_password(db, monkeypatch):
    monkeypatch.setenv("SEED_USER_PASSWORD", "")
    with pytest.raises(CommandError):
        call_command("seed")
    monkeypatch.setenv("SEED_USER_PASSWORD", "change-me")
    with pytest.raises(CommandError):
        call_command("seed")
    assert counts()["students"] == 0

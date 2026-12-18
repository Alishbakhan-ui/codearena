"""Problem, test case and exam rules (problems/models.py)."""
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from problems.models import Exam, Problem
from problems.models import TestCase as Case


def test_published_problem_has_no_blockers(problem):
    assert problem.publish_blockers() == []


def test_problem_needs_enough_test_cases(db, teacher):
    problem = Problem.objects.create(title="Empty", slug="empty", statement="x", created_by=teacher)
    reasons = " ".join(problem.publish_blockers())
    assert "public" in reasons and "hidden" in reasons and "reference solution" in reasons


def test_problem_needs_a_passed_reference_check(problem):
    problem.reference_check_status = Problem.ReferenceCheckStatus.FAILED
    assert any("reference check" in reason for reason in problem.publish_blockers())


def test_test_case_counts(problem):
    assert problem.count_test_cases() == (2, 8)


def test_weights_must_add_up_to_100(problem):
    problem.test_weight_percent, problem.ai_weight_percent = 70, 20
    with pytest.raises(ValidationError):
        problem.clean()
    problem.ai_weight_percent = 30
    problem.clean()


def test_teacher_can_edit_only_own_problem(problem, teacher, other_teacher, admin):
    assert problem.can_edit(teacher)
    assert not problem.can_edit(other_teacher)
    assert problem.can_edit(admin)


def make_exam(**changes):
    now = timezone.now()
    values = dict(title="E", opens_at=now, closes_at=now + timedelta(hours=2), duration_minutes=60)
    values.update(changes)
    return Exam(**values)


def test_exam_gets_an_eight_character_access_code(db):
    exam = make_exam()
    exam.save()
    assert len(exam.access_code) == 8 and exam.access_code.isalnum()


def test_exam_access_codes_are_unique(db):
    codes = set()
    for number in range(20):
        exam = make_exam(title=f"E{number}")
        exam.save()
        codes.add(exam.access_code)
    assert len(codes) == 20


def test_exam_must_close_after_it_opens():
    now = timezone.now()
    with pytest.raises(ValidationError):
        make_exam(opens_at=now, closes_at=now - timedelta(hours=1)).clean()


def test_exam_duration_cannot_exceed_the_window():
    with pytest.raises(ValidationError):
        make_exam(duration_minutes=180).clean()


def test_exam_rejects_unknown_language():
    with pytest.raises(ValidationError):
        make_exam(allowed_languages=["python", "cobol"]).clean()


def test_exam_password_is_stored_hashed(db):
    exam = make_exam()
    exam.set_password("open-sesame")
    exam.save()
    assert exam.password != "open-sesame"
    assert exam.check_password("open-sesame")
    assert not exam.check_password("wrong")


def test_exam_without_password_rejects_any_password(db):
    exam = make_exam()
    exam.save()
    assert not exam.has_password
    assert not exam.check_password("")


def test_exam_time_status():
    now = timezone.now()
    assert make_exam(opens_at=now + timedelta(hours=1), closes_at=now + timedelta(hours=3)).time_status == "Upcoming"
    assert make_exam().time_status == "Open"
    assert make_exam(opens_at=now - timedelta(hours=3), closes_at=now - timedelta(hours=1)).time_status == "Closed"

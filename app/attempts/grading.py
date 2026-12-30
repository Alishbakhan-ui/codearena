"""
The marks of a test: the counted score per problem, overrides, totals,
standings and analytics.

Used by the teacher's results page, analytics, CSV and results email AND by
the student pages, so everybody sees the same numbers.

Per problem, only the student's finished "Submit"s in this test count (runs
never count, and Internal Errors are not the student's fault, so they count
neither as a score nor as a wrong attempt):

1. Each finished Submit gets a score after the wrong-attempt penalty:
       test_score - (wrong Submits before it) x penalty% x the problem's marks
   never below 0. "Wrong" = finished and not Accepted.
2. The counted score follows the test's setting:
       best -> the highest of these scores (the latest one on a tie)
       last -> the score of the latest one
3. If the teacher overrode the score (ScoreOverride), the newest override
   that was not removed replaces it.

FINAL SCORE = the override if there is one; otherwise, when the AI review of
the counted submission is done (Task 6),
       counted test score x test weight% + (AI score/100 x marks) x AI weight%
rounded to 2 decimals (combine_scores, used in ProblemResult.final only);
when the AI review was skipped or failed, the counted test score. The AI never
changes which submission counts (that is decided by the test score only).

exam_results() loads everything for a whole test in three queries.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.core.exceptions import ObjectDoesNotExist

from judge.constants import Verdict
from judge.models import Submission
from problems.models import Exam

from .models import ScoreOverride

IN_PROGRESS = (Submission.Status.QUEUED, Submission.Status.RUNNING)
SCORE_BANDS = 10  # Score distribution: bands of 10%.


def combine_scores(test_score, ai_score, marks, test_weight_percent, ai_weight_percent):
    """
    The FINAL SCORE with the AI judge (Task 6):
        test_score x test_weight_percent/100 + (ai_score/100 x marks) x ai_weight_percent/100
    test_score is in marks (0..marks), ai_score is 0-100. Rounded to 2 decimals.
    Also used for Submission.final_score (judge/ai_review.py).
    """
    test_part = test_score * test_weight_percent / 100
    ai_part = (ai_score / 100 * marks) * ai_weight_percent / 100
    return round(test_part + ai_part, 2)


def review_of(submission):
    """The submission's AIReview, or None (no query when it was loaded with select_related)."""
    if submission is None:
        return None
    try:
        return submission.ai_review
    except ObjectDoesNotExist:
        return None


@dataclass
class ScoredSubmission:
    submission: Submission
    score: float  # The test score after the wrong-attempt penalty.
    penalty: float  # Marks taken off by the penalty.


@dataclass
class ProblemResult:
    entry: object  # problems.ExamProblem (with .problem loaded)
    submissions: list  # The student's Submits for this problem, oldest first, any status.
    scored: list  # ScoredSubmission for each finished one, oldest first.
    counted: ScoredSubmission | None
    override: ScoreOverride | None

    @property
    def problem(self):
        return self.entry.problem

    @property
    def marks(self):
        return self.entry.problem.marks

    @property
    def computed(self):
        """The counted test score (after the penalty), 0 if nothing was judged."""
        return self.counted.score if self.counted else 0.0

    @property
    def is_overridden(self):
        return self.override is not None

    @property
    def ai_score(self):
        """The AI score (0-100) of the counted submission, or None (no done AI review)."""
        if not self.counted:
            return None
        return self.counted.submission.ai_score

    @property
    def ai_review(self):
        """The AIReview of the submission a results cell links to, or None."""
        return review_of(self.link_submission)

    @property
    def combined(self):
        """The counted test score with the AI part (when the AI review is done), before any override."""
        ai_score = self.ai_score
        if ai_score is None:
            return self.computed
        problem = self.problem
        return combine_scores(self.computed, ai_score, problem.marks, problem.test_weight_percent,
                              problem.ai_weight_percent)

    @property
    def final(self):
        # FINAL SCORE: the override wins; else the test score combined with the
        # AI part when the AI review is done; else the counted test score.
        return self.override.new_score if self.override else self.combined

    @property
    def counted_submission(self):
        return self.counted.submission if self.counted else None

    @property
    def link_submission(self):
        """The submission a results cell links to: the counted one, else the latest."""
        if self.counted:
            return self.counted.submission
        return self.submissions[-1] if self.submissions else None

    @property
    def judging(self):
        return any(submission.status in IN_PROGRESS for submission in self.submissions)

    @property
    def submitted(self):
        return bool(self.submissions)

    @property
    def accepted(self):
        return any(submission.verdict == Verdict.ACCEPTED for submission in self.submissions)

    def score_of(self, submission_id):
        """The ScoredSubmission for one submission, or None (not finished / not a Submit)."""
        for item in self.scored:
            if item.submission.pk == submission_id:
                return item
        return None


@dataclass
class AttemptResult:
    attempt: object  # ExamAttempt
    problems: list = field(default_factory=list)  # ProblemResult per problem, in test order.

    @property
    def total(self):
        return round(sum(result.final for result in self.problems), 2)

    @property
    def out_of(self):
        return sum(result.marks for result in self.problems)

    @property
    def percent(self):
        return self.total / self.out_of * 100 if self.out_of else 0.0

    @property
    def overridden_count(self):
        return sum(1 for result in self.problems if result.is_overridden)

    def for_problem(self, problem_id):
        for result in self.problems:
            if result.problem.pk == problem_id:
                return result
        return None


def score_problem(exam, entry, submissions, override=None):
    """The ProblemResult for one student and one problem (see the module docstring)."""
    marks = entry.problem.marks
    step = exam.wrong_attempt_penalty / 100 * marks
    scored = []
    wrong = 0
    for submission in submissions:
        if submission.status != Submission.Status.FINISHED or submission.test_score is None:
            continue
        penalty = min(submission.test_score, wrong * step)
        scored.append(ScoredSubmission(submission, round(submission.test_score - penalty, 2), round(penalty, 2)))
        if submission.verdict != Verdict.ACCEPTED:
            wrong += 1

    counted = None
    if scored:
        if exam.counted_submission == Exam.CountedSubmission.LAST:
            counted = scored[-1]
        else:
            # max() keeps the first of equal items; reversed: the latest wins a tie.
            counted = max(reversed(scored), key=lambda item: item.score)
    return ProblemResult(entry=entry, submissions=list(submissions), scored=scored, counted=counted,
                         override=override)


def exam_results(exam, attempts=None, entries=None):
    """{attempt.pk: AttemptResult} for the given attempts (default: every attempt of the test)."""
    if entries is None:
        entries = list(exam.exam_problems.select_related("problem"))
    if attempts is None:
        attempts = exam.attempts.select_related("student")
    attempts = list(attempts)
    if not attempts:
        return {}

    submissions = defaultdict(list)
    query = (
        Submission.objects.filter(
            exam=exam, kind=Submission.Kind.SUBMIT, user_id__in=[attempt.student_id for attempt in attempts]
        )
        .select_related("ai_review")
        .defer("code", "compile_output", "custom_input", "ai_review__raw_response")
        .order_by("created_at", "id")
    )
    for submission in query:
        submissions[(submission.user_id, submission.problem_id)].append(submission)

    overrides = {}
    active = ScoreOverride.objects.filter(attempt__in=attempts, removed_at__isnull=True).select_related("teacher")
    for override in active.order_by("created_at", "id"):
        overrides[(override.attempt_id, override.problem_id)] = override  # The newest one wins.

    results = {}
    for attempt in attempts:
        results[attempt.pk] = AttemptResult(attempt, [
            score_problem(
                exam, entry,
                submissions.get((attempt.student_id, entry.problem_id), []),
                overrides.get((attempt.pk, entry.problem_id)),
            )
            for entry in entries
        ])
    return results


def attempt_result(attempt):
    """The AttemptResult of one attempt."""
    return exam_results(attempt.exam, [attempt])[attempt.pk]


def standings(results):
    """
    Rank, student and total for every attempt that was started, best first.
    Equal totals share a rank (1, 1, 3). Needs attempt.student loaded.
    """
    started = [result for result in results.values() if result.attempt.started_at is not None]
    started.sort(key=lambda result: (-result.total, result.attempt.student.display_name.lower()))
    rows = []
    rank = 0
    previous = None
    for position, result in enumerate(started, start=1):
        if result.total != previous:
            rank, previous = position, result.total
        rows.append({
            "rank": rank,
            "student": result.attempt.student,
            "attempt_id": result.attempt.pk,
            "total": result.total,
            "out_of": result.out_of,
        })
    return rows


def _percent(part, whole):
    return round(100 * part / whole) if whole else None


def exam_analytics(entries, results):
    """
    Numbers for the Analytics tab. Only attempts that were started count.

    acceptance rate = students with an Accepted Submit / students who submitted
    (per problem; for the whole test: over all student-problem pairs).
    """
    started = [result for result in results.values() if result.attempt.started_at is not None]
    count = len(started)
    out_of = sum(entry.problem.marks for entry in entries)

    bands = [0] * SCORE_BANDS
    for result in started:
        band = int(result.percent // (100 / SCORE_BANDS))
        bands[min(SCORE_BANDS - 1, max(0, band))] += 1
    width = 100 // SCORE_BANDS
    band_rows = [
        {
            "label": f"{index * width}–{100 if index == SCORE_BANDS - 1 else index * width + width - 1}%",
            "count": number,
            "width": round(100 * number / count) if count else 0,
        }
        for index, number in enumerate(bands)
    ]

    problems = []
    pairs_submitted = pairs_accepted = 0
    for index, entry in enumerate(entries):
        per_student = [result.problems[index] for result in started]
        submitted = [result for result in per_student if result.submitted]
        accepted = [result for result in submitted if result.accepted]
        pairs_submitted += len(submitted)
        pairs_accepted += len(accepted)
        verdicts = Counter(
            submission.verdict for result in per_student for submission in result.submissions if submission.verdict
        )
        problems.append({
            "entry": entry,
            "problem": entry.problem,
            "attempts": sum(len(result.submissions) for result in per_student),
            "students_submitted": len(submitted),
            "students_accepted": len(accepted),
            "acceptance": _percent(len(accepted), len(submitted)),
            "average": round(sum(result.final for result in per_student) / count, 2) if count else None,
            "verdicts": verdicts.most_common(4),
        })

    return {
        "started": count,
        "out_of": out_of,
        "average": round(sum(result.total for result in started) / count, 2) if count else None,
        "average_percent": _percent(sum(result.total for result in started), out_of * count) if count else None,
        "acceptance": _percent(pairs_accepted, pairs_submitted),
        "pairs_accepted": pairs_accepted,
        "pairs_submitted": pairs_submitted,
        "bands": band_rows,
        "problems": problems,
    }

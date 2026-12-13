import pytest

from app.module_Gap_Check.domain import GapCheckConflict, GapPolicy, NextAction, assess_coverage


@pytest.mark.parametrize(
    ("links", "budget", "limit", "coverage", "action", "reason"),
    [
        ((("sq1",), ("sq1",)), 1, 1, 0.5, NextAction.CREATE_DRAFT, "search_budget_exhausted"),
        ((("sq2", "sq1"),), 1, 1, 1.0, NextAction.PROCEED, "coverage_complete"),
        ((), 1, 2, 0.0, NextAction.CREATE_DRAFT, "targeted_search_not_enabled"),
    ],
)
def test_coverage_counts_unique_questions(links, budget, limit, coverage, action, reason):
    decision = assess_coverage(("sq1", "sq2"), links, budget_used=budget, policy=GapPolicy(limit))
    assert decision.coverage == coverage
    assert decision.next_action == action
    assert decision.reason_code == reason
    assert decision.covered == ("sq1", "sq2")[:int(coverage * 2)]
    assert decision.missing == ("sq1", "sq2")[int(coverage * 2):]


@pytest.mark.parametrize("questions", [(), ("sq1", "sq1"), (" ",)])
def test_coverage_rejects_invalid_plan_questions(questions):
    with pytest.raises(GapCheckConflict, match="gap_invalid_plan_subquestions"):
        assess_coverage(questions, (), budget_used=1, policy=GapPolicy())


def test_coverage_rejects_links_outside_the_approved_plan():
    with pytest.raises(GapCheckConflict, match="gap_invalid_evidence_links"):
        assess_coverage(("sq1",), (("other",),), budget_used=1, policy=GapPolicy())

from dataclasses import dataclass
from enum import Enum
from uuid import UUID


class NextAction(str, Enum):
    PROCEED = "proceed"
    RETURN_TO_SEARCH = "return_to_search"
    RETURN_TO_A1 = "return_to_a1"
    CREATE_DRAFT = "create_draft"


class GapCheckConflict(ValueError):
    pass


@dataclass(frozen=True)
class GapPolicy:
    max_search_rounds: int = 1
    version = "coverage_v1"

    def __post_init__(self) -> None:
        if self.max_search_rounds < 1:
            raise ValueError("Gap Check requires a positive Search round budget.")


@dataclass(frozen=True)
class GapAssessmentRef:
    assessment_id: UUID
    assessment_iteration: int
    search_iteration: int
    next_action: NextAction
    evidence_ids: tuple[UUID, ...]
    reason: str | None = None


@dataclass(frozen=True)
class CoverageDecision:
    coverage: float
    covered: tuple[str, ...]
    missing: tuple[str, ...]
    next_action: NextAction
    reason_code: str


def assess_coverage(
    question_ids: tuple[str, ...], evidence_links: tuple[tuple[str, ...], ...],
    *, budget_used: int, policy: GapPolicy,
) -> CoverageDecision:
    if not question_ids or any(not item.strip() for item in question_ids) or len(set(question_ids)) != len(question_ids):
        raise GapCheckConflict("gap_invalid_plan_subquestions")
    linked = {item for links in evidence_links for item in links}
    if not linked <= set(question_ids):
        raise GapCheckConflict("gap_invalid_evidence_links")
    covered = tuple(item for item in question_ids if item in linked)
    missing = tuple(item for item in question_ids if item not in linked)
    if not missing:
        return CoverageDecision(1.0, covered, missing, NextAction.PROCEED, "coverage_complete")
    reason = "search_budget_exhausted" if budget_used >= policy.max_search_rounds else "targeted_search_not_enabled"
    return CoverageDecision(len(covered) / len(question_ids), covered, missing, NextAction.CREATE_DRAFT, reason)

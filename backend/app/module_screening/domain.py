from dataclasses import dataclass
from enum import Enum
from uuid import UUID

from app.module_planning.domain import PlanCriterion


class Decision(str, Enum):
    INCLUDE = "include"
    EXCLUDE = "exclude"
    UNCERTAIN = "uncertain"


class ScreeningConflict(ValueError):
    pass


class StaleContext(ScreeningConflict):
    """The screening state changed while the agent was preparing a proposal."""


class StaleScreeningContext(StaleContext):
    """A candidate's decision changed after the agent read it."""


class StaleRunOrPlan(StaleContext):
    """The run or approved plan changed during screening."""


@dataclass(frozen=True)
class DecisionMarker:
    plan_id: UUID
    latest_version: int


class CandidateNotFound(LookupError):
    pass


def approved_criteria(criteria: list[PlanCriterion] | dict) -> dict[str, str]:
    """Read criterion IDs from the approved plan and support older A1 snapshots."""
    if isinstance(criteria, list):
        result = {entry["id"]: entry["text"] for entry in criteria}
        if not result or len(result) != len(criteria) or any(
            not key.strip() or not text.strip() for key, text in result.items()
        ):
            raise ScreeningConflict("Invalid approved screening criteria.")
        return result

    result = {}
    for group in ("inclusion", "exclusion"):
        entries = criteria.get(group, [])
        if not isinstance(entries, list):
            raise ScreeningConflict(f"Invalid approved {group} criteria.")
        for index, entry in enumerate(entries, start=1):
            if not isinstance(entry, str) or not entry.strip():
                raise ScreeningConflict(f"Invalid approved {group} criterion at position {index}.")
            result[f"{group}:{index}"] = entry
    if not result:
        raise ScreeningConflict("The approved plan must contain screening criteria.")
    return result


@dataclass(frozen=True)
class IncludedCandidate:
    candidate_id: UUID
    screening_decision_id: UUID


@dataclass(frozen=True)
class ScreeningHandoff:
    undecided_count: int
    included: tuple[IncludedCandidate, ...]

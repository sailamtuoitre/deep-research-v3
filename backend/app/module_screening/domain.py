from dataclasses import dataclass
from enum import Enum
from uuid import UUID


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
    candidate_id: UUID
    run_version: int
    plan_id: UUID
    plan_version: int
    latest_decision_version: int | None


class CandidateNotFound(LookupError):
    pass


def approved_criteria(criteria: dict) -> dict[str, str]:
    """Identify each text criterion by its position in the immutable A1 snapshot."""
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

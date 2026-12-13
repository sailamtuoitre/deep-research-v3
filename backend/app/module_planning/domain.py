from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from typing_extensions import TypedDict


INITIAL_PLAN_VERSION = 1


class PlanSubquestion(TypedDict):
    id: str
    text: str


def normalize_subquestions(
    questions: list[PlanSubquestion] | list[str],
) -> list[PlanSubquestion]:
    return [
        PlanSubquestion(id=f"sq{index}", text=item) if isinstance(item, str) else item
        for index, item in enumerate(questions, start=1)
    ]


class PlanCriterion(TypedDict):
    id: str
    kind: Literal["inclusion", "exclusion"]
    text: str


class PlanQuery(TypedDict):
    id: str
    source: str
    text: str


class MaterializedPlan(TypedDict):
    subquestions: list[PlanSubquestion]
    criteria: list[PlanCriterion]
    queries: list[PlanQuery]
    sources: list[str]


@dataclass(frozen=True)
class Plan:
    id: UUID
    run_id: UUID
    version: int
    subquestions: list[PlanSubquestion] | list[str]
    criteria: list[PlanCriterion] | dict[str, Any]
    queries: list[PlanQuery] | list[str]
    sources: list[str]
    created_at: datetime


@dataclass(frozen=True)
class PlanView:
    id: UUID
    run_id: UUID
    version: int
    subquestions: list[dict]
    criteria: list[dict]
    queries: list[dict]
    sources: list[str]

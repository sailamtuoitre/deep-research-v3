from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from typing_extensions import TypedDict


INITIAL_PLAN_VERSION = 1


class PlanQuery(TypedDict):
    id: str
    source: str
    text: str


@dataclass(frozen=True)
class Plan:
    id: UUID
    run_id: UUID
    version: int
    subquestions: list[str]
    criteria: dict[str, Any]
    queries: list[str]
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

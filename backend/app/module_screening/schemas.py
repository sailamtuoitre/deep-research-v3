from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .domain import Decision

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DecisionCreate(BaseModel):
    decision: Decision
    criterion_ids: list[NonBlank] = Field(min_length=1)
    reason: NonBlank


class DecisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    candidate_id: UUID
    version: int
    decision: Decision
    criterion_ids: list[str]
    reason: str
    actor_id: UUID
    created_at: datetime


class AgentDecisionResponse(DecisionResponse):
    source: Literal["agent", "rule"]
    prompt_version: str | None
    model: str | None


class CriteriaResponse(BaseModel):
    plan_id: UUID
    plan_version: int
    criteria: dict[str, str]

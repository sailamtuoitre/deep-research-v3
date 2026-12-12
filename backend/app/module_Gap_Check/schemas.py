from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .domain import NextAction

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AssessmentCreate(BaseModel):
    plan_id: UUID
    coverage: Annotated[float, Field(strict=True, ge=0, le=1)]
    missing_evidence: list[NonBlank] = Field(default_factory=list)
    contradictions: list[NonBlank] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    budget_used: Annotated[int, Field(strict=True, ge=0, le=2147483647)]
    next_action: NextAction
    reason: NonBlank


class AssessmentResponse(AssessmentCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    iteration: int
    actor_id: UUID
    created_at: datetime

from typing import Annotated, Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, model_validator

from .domain import Decision


class SnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID
    plan_version: int
    run_state_version: int
    payload: dict[str, Any]
    content_hash: str
    created_at: AwareDatetime


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    snapshot_id: UUID
    gate: str
    status: str
    created_at: AwareDatetime
    snapshot: SnapshotResponse
    is_current: bool = False


class SubmitDecisionRequest(BaseModel):
    snapshot_id: UUID
    decision: Decision
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = None

    @model_validator(mode="after")
    def require_reason(self) -> "SubmitDecisionRequest":
        if self.decision != Decision.APPROVE and self.reason is None:
            raise ValueError("Provide a reason for rejection or revision.")
        return self


class ApprovalDecisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    approval_request_id: UUID
    actor_id: UUID
    decision: Decision
    reason: str | None
    decided_at: AwareDatetime
    status: str = ""

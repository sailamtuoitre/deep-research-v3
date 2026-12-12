from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extracted_result: NonBlank
    evidence_ids: Annotated[list[UUID], Field(min_length=1)]
    interpretation: NonBlank | None = None


class FindingsCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_snapshot_id: UUID
    findings: Annotated[list[Finding], Field(min_length=1)] | None = None


FindingsStatus = Literal["current", "stale"]


class FindingResponse(Finding):
    @computed_field
    @property
    def interpretation_status(self) -> Literal["unverified"] | None:
        """Only extracted_result is checked against the approved excerpts."""
        return "unverified" if self.interpretation is not None else None


class FindingsResponse(BaseModel):
    id: UUID
    run_id: UUID
    plan_id: UUID
    evidence_snapshot_id: UUID
    status: FindingsStatus
    findings: list[FindingResponse]
    created_at: datetime

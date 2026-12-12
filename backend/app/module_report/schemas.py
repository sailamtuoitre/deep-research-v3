from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.module_Reading.schemas import SourceHash, SourceLocator
from app.module_synthesis.schemas import FindingResponse


ReportStatus = Literal["draft", "reviewed"]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ReportStatus
    finding_id: UUID | None = None
    limitations: list[NonBlank] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_finding(self):
        if (self.status == "reviewed") != (self.finding_id is not None):
            raise ValueError("Provide finding_id for a reviewed report only.")
        return self


class Reference(BaseModel):
    evidence_id: UUID
    paper_id: UUID
    source_url: str
    source_version: str | None
    source_hash: SourceHash
    locator: SourceLocator


class ReportContent(BaseModel):
    gap_assessment_id: UUID
    evidence_snapshot_id: UUID | None
    findings: list[FindingResponse]


class ReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    plan_id: UUID
    finding_id: UUID | None
    version: int
    status: ReportStatus
    content: ReportContent
    references: list[Reference]
    limitations: list[str]
    created_at: datetime

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


SourceHash = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Locator(BaseModel):
    kind: Literal["jats_paragraph"] = "jats_paragraph"
    paragraph: int = Field(ge=1, strict=True)
    section: list[str]


class PdfLocator(BaseModel):
    kind: Literal["pdf_page"] = "pdf_page"
    page: int = Field(ge=1, strict=True)


SourceLocator = Annotated[Locator | PdfLocator, Field(discriminator="kind")]


class Passage(BaseModel):
    locator: SourceLocator
    text: str


class FullTextResponse(BaseModel):
    candidate_id: UUID
    source_url: str
    source_version: str | None
    source_hash: SourceHash
    passages: list[Passage]


class EvidenceCreate(BaseModel):
    source_hash: SourceHash
    paragraph: int | None = Field(default=None, ge=1, strict=True)
    page: int | None = Field(default=None, ge=1, strict=True)
    excerpt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


    @model_validator(mode="after")
    def require_one_locator(self):
        if (self.paragraph is None) == (self.page is None):
            raise ValueError("Provide exactly one of paragraph or page.")
        return self


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    candidate_id: UUID
    plan_id: UUID
    plan_version: int
    paper_id: UUID
    source_url: str
    source_version: str | None
    source_hash: SourceHash
    locator: SourceLocator
    excerpt: str
    verification_status: Literal["source_verified"]
    created_at: datetime


class AgentEvidenceResponse(BaseModel):
    evidences: list[EvidenceResponse]
    missing_reason: str | None = None

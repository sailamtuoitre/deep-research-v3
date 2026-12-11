from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID
    iteration: int
    source: str
    query: str
    attempt_no: int
    status: str
    result_count: int | None
    error_code: str | None
    started_at: datetime
    finished_at: datetime | None


class PaperResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    normalized_doi: str | None
    pmids: list[str]
    europe_pmc_ids: list[str]
    arxiv_ids: list[str]
    title: str
    authors: list[str]
    published_year: int | None


class DiscoveryResponse(BaseModel):
    attempt_id: UUID
    source: str
    query: str
    pmid: str | None
    source_record_id: str | None = None
    source_collection: str | None = None


class CandidateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID
    first_seen_at: datetime
    paper: PaperResponse
    provenance: list[DiscoveryResponse]

from dataclasses import dataclass
from hashlib import sha256
from typing import Literal
from uuid import UUID

from app.module_screening.domain import IncludedCandidate


class ReadingConflict(ValueError):
    pass


class FullTextError(RuntimeError):
    def __init__(self, code: str, status_code: int):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class FullText:
    source_url: str
    source_version: str | None
    content: bytes
    format: Literal["jats", "pdf"] = "jats"

    @property
    def source_hash(self) -> str:
        return sha256(self.content).hexdigest()


def normalize_text(value: str) -> str:
    return " ".join(value.split())


def matching_excerpt(value: str, passage_text: str) -> str | None:
    excerpt = normalize_text(value)
    return excerpt if excerpt and excerpt in normalize_text(passage_text) else None


MissingCode = Literal["full_text_unavailable", "no_matching_evidence"]


class ReadingBlocked(ReadingConflict):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ReadingResultRef:
    id: UUID
    candidate_id: UUID
    screening_decision_id: UUID
    status: Literal["completed", "missing"]
    evidence_ids: tuple[UUID, ...]
    missing_code: MissingCode | None
    missing_reason: str | None
    plan_version: int
    source_hash: str | None


@dataclass(frozen=True)
class ReadingProgress:
    undecided_count: int
    pending: tuple[IncludedCandidate, ...]
    results: tuple[ReadingResultRef, ...]


@dataclass(frozen=True)
class GapEvidence:
    evidence_id: UUID
    reading_result_id: UUID
    candidate_id: UUID
    screening_decision_id: UUID
    subquestion_ids: tuple[str, ...]
    source_hash: str


@dataclass(frozen=True)
class GapInputs:
    reading: ReadingProgress
    evidence: tuple[GapEvidence, ...]

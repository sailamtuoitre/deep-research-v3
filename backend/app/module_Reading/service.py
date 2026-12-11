from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.service import get_approved_plan
from app.module_runs import service as runs
from app.module_runs.domain import RunStatus
from app.module_screening import service as screening
from app.module_screening.domain import CandidateNotFound, Decision
from app.module_search import service as search
from app.module_search.schemas import PaperResponse

from . import repository
from .domain import ReadingConflict, normalize_text
from .jats import read_passages
from .models import EvidenceRecord
from .pdf import read_pdf_passages
from .ports import FullTextProvider
from .schemas import EvidenceCreate, EvidenceResponse, FullTextResponse, Locator, PdfLocator


@dataclass(frozen=True)
class ReadingTarget:
    paper: PaperResponse
    plan_id: UUID
    plan_version: int
    run_version: int
    screening_id: UUID


def _target(db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID) -> ReadingTarget:
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
    candidate = search.get_candidate(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    if candidate is None:
        raise CandidateNotFound("Candidate not found.")
    plan = get_approved_plan(db, run=run)
    if run.status != RunStatus.SEARCHING or plan.id != candidate.plan_id:
        raise ReadingConflict("Reading requires a candidate from the current approved plan.")
    decision = screening.get_latest_decision(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    if decision is None or decision.decision != Decision.INCLUDE:
        raise ReadingConflict("The latest screening decision must be include.")
    return ReadingTarget(candidate.paper, plan.id, plan.version, run.state_version, decision.id)


def _read(provider: FullTextProvider, target: ReadingTarget, candidate_id: UUID) -> FullTextResponse:
    full_text = provider.fetch(target.paper)
    if full_text.format == "pdf":
        version, passages = None, read_pdf_passages(full_text.content)
    else:
        version, passages = read_passages(full_text.content)
    return FullTextResponse(
        candidate_id=candidate_id, source_url=full_text.source_url,
        source_version=version or full_text.source_version, source_hash=full_text.source_hash, passages=passages,
    )


def get_full_text(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID, provider: FullTextProvider,
) -> FullTextResponse:
    with db.begin():
        target = _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    result = _read(provider, target, candidate_id)
    with db.begin():
        if _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id) != target:
            raise ReadingConflict("Run, source identity or screening changed during Reading.")
    return result


def record_evidence(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
    provider: FullTextProvider, request: EvidenceCreate,
) -> EvidenceResponse:
    with db.begin():
        target = _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    result = _read(provider, target, candidate_id)
    if request.source_hash != result.source_hash:
        raise ReadingConflict("Full text changed. Read the current source before citing it.")
    excerpt = normalize_text(request.excerpt)
    passage = next((item for item in result.passages if (
        isinstance(item.locator, PdfLocator) and item.locator.page == request.page
        or isinstance(item.locator, Locator) and item.locator.paragraph == request.paragraph
    )), None)
    if passage is None or excerpt not in passage.text:
        raise ReadingConflict("Excerpt does not match the selected source location.")

    with db.begin():
        if _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id) != target:
            raise ReadingConflict("Run, source identity or screening changed during Reading.")
        evidence = repository.insert_evidence(db, EvidenceRecord(
            run_id=run_id, candidate_id=candidate_id, plan_id=target.plan_id,
            plan_version=target.plan_version, paper_id=target.paper.id, source_url=result.source_url,
            source_version=result.source_version, source_hash=result.source_hash,
            locator=passage.locator.model_dump(), excerpt=excerpt, verification_status="source_verified",
        ))
        return EvidenceResponse.model_validate(evidence)


def list_evidence(db: Session, *, caller_id: UUID, run_id: UUID) -> list[EvidenceResponse]:
    runs.get_run(db, caller_id=caller_id, run_id=run_id)
    return [EvidenceResponse.model_validate(row) for row in repository.list_evidence(db, run_id=run_id)]

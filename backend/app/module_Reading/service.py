from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.module_Approval.a1_queries import get_approved_plan
from app.module_planning.domain import PlanSubquestion
from app.module_runs import service as runs
from app.module_runs.domain import RunStatus
from app.module_screening import service as screening
from app.module_screening.domain import CandidateNotFound, Decision
from app.module_search import service as search
from app.module_search.domain import SearchProgress, SearchStatus
from app.module_search.schemas import PaperResponse
from app.shared.llm import ProposalRejected

from . import repository
from .agent import Passage, ReadingAgent, ReadingContext, ReadingProposal
from .domain import FullTextError, GapEvidence, GapInputs, MissingCode, ReadingBlocked, ReadingConflict, ReadingProgress, ReadingResultRef, matching_excerpt
from .jats import read_passages
from .models import EvidenceRecord, ReadingResult
from .pdf import read_pdf_passages
from .ports import FullTextProvider
from .schemas import (
    AgentEvidenceResponse,
    EvidenceCreate,
    EvidenceResponse,
    FullTextResponse,
    Locator,
    PdfLocator,
    SourceLocator,
)


@dataclass(frozen=True)
class ReadingTarget:
    paper: PaperResponse
    plan_id: UUID
    plan_version: int
    run_version: int
    screening_id: UUID
    subquestions: list[PlanSubquestion] | list[str]


@dataclass(frozen=True)
class PassageIndex:
    passages: list[Passage]
    locators: dict[str, SourceLocator]

    @classmethod
    def from_full_text(cls, source: FullTextResponse) -> "PassageIndex":
        passages = []
        locators = {}
        for i, passage in enumerate(source.passages, start=1):
            passage_id = f"p{i}"
            passages.append(Passage(id=passage_id, text=passage.text))
            locators[passage_id] = passage.locator
        return cls(passages=passages, locators=locators)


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
    return ReadingTarget(
        candidate.paper, plan.id, plan.version, run.state_version, decision.id, plan.subquestions,
    )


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
    passage = next((item for item in result.passages if (
        isinstance(item.locator, PdfLocator) and item.locator.page == request.page
        or isinstance(item.locator, Locator) and item.locator.paragraph == request.paragraph
    )), None)
    excerpt = matching_excerpt(request.excerpt, passage.text) if passage is not None else None
    if passage is None or excerpt is None:
        raise ReadingConflict("Excerpt does not match the selected source location.")

    with db.begin():
        if _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id) != target:
            raise ReadingConflict("Run, source identity or screening changed during Reading.")
        return _insert_verified(db, run_id, target, result, passage.locator, excerpt)


def _insert_verified(
    db: Session, run_id: UUID, target: ReadingTarget, source: FullTextResponse,
    locator: SourceLocator, excerpt: str, *, reading_result_id: UUID | None = None,
    subquestion_ids: list[str] | None = None,
) -> EvidenceResponse:
    evidence = repository.insert_evidence(db, EvidenceRecord(
        run_id=run_id, candidate_id=source.candidate_id, plan_id=target.plan_id,
        plan_version=target.plan_version, paper_id=target.paper.id, source_url=source.source_url,
        source_version=source.source_version, source_hash=source.source_hash,
        reading_result_id=reading_result_id, subquestion_ids=subquestion_ids,
        locator=locator.model_dump(), excerpt=excerpt, verification_status="source_verified",
    ))
    return EvidenceResponse.model_validate(evidence)


def _load_agent_source(
    db: Session, caller_id: UUID, run_id: UUID, candidate_id: UUID, provider: FullTextProvider,
) -> tuple[ReadingTarget, FullTextResponse]:
    with db.begin():
        target = _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    return target, _read(provider, target, candidate_id)


def _verify_proposal(
    index: PassageIndex, proposal: ReadingProposal, subquestion_ids: set[str],
) -> list[tuple[SourceLocator, str, list[str]]]:
    if bool(proposal.evidences) == (proposal.missing_reason is not None) or (
        proposal.missing_reason is not None and not proposal.missing_reason.strip()
    ):
        raise ProposalRejected("Expected evidence or a missing reason.")
    texts = {passage.id: passage.text for passage in index.passages}
    verified = []
    for evidence in proposal.evidences:
        locator = index.locators.get(evidence.passage_id)
        text = texts.get(evidence.passage_id)
        if locator is None or text is None:
            raise ProposalRejected("Unknown passage_id.")
        excerpt = matching_excerpt(evidence.excerpt, text)
        if excerpt is None:
            raise ProposalRejected("Excerpt does not match the indexed passage.")
        if not evidence.subquestion_ids or not set(evidence.subquestion_ids) <= subquestion_ids:
            raise ProposalRejected("Evidence refers to a subquestion outside the approved plan.")
        verified.append((locator, excerpt, list(dict.fromkeys(evidence.subquestion_ids))))
    return verified


def _save_agent_proposal(
    db: Session, caller_id: UUID, run_id: UUID, target: ReadingTarget, source: FullTextResponse,
    verified: list[tuple[SourceLocator, str, list[str]]], missing_reason: str | None,
) -> AgentEvidenceResponse:

    with db.begin():
        if _target(db, caller_id=caller_id, run_id=run_id, candidate_id=source.candidate_id) != target:
            raise ReadingConflict("Run, source identity or screening changed during Reading.")
        return AgentEvidenceResponse(
            evidences=[
                _insert_verified(db, run_id, target, source, locator, excerpt, subquestion_ids=ids)
                for locator, excerpt, ids in verified
            ],
            missing_reason=missing_reason,
        )


async def record_agent_evidence(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
    provider: FullTextProvider, agent: ReadingAgent,
) -> AgentEvidenceResponse:
    target, source = await run_in_threadpool(_load_agent_source, db, caller_id, run_id, candidate_id, provider)
    verified, missing_reason = await _prepare_proposal(target, source, agent)
    return await run_in_threadpool(
        _save_agent_proposal, db, caller_id, run_id, target, source, verified, missing_reason,
    )


async def _prepare_proposal(
    target: ReadingTarget, source: FullTextResponse, agent: ReadingAgent,
) -> tuple[list[tuple[SourceLocator, str, list[str]]], str | None]:
    index = PassageIndex.from_full_text(source)
    ctx = ReadingContext.from_passages(
        candidate_id=str(source.candidate_id), source_hash=source.source_hash,
        passages=index.passages, subquestions=target.subquestions,
    )
    ctx.paper_title = target.paper.title
    ctx.pdf_page_ids = frozenset(
        passage_id for passage_id, locator in index.locators.items() if isinstance(locator, PdfLocator)
    )
    ctx.sections = {
        passage_id: tuple(locator.section) if isinstance(locator, Locator) else (f"Page {locator.page}",)
        for passage_id, locator in index.locators.items()
    }
    proposal = (await agent.propose(ctx.model_copy(deep=True))).output
    return _verify_proposal(index, proposal, {question.id for question in ctx.subquestions}), proposal.missing_reason


def list_evidence(db: Session, *, caller_id: UUID, run_id: UUID) -> list[EvidenceResponse]:
    runs.get_run(db, caller_id=caller_id, run_id=run_id)
    return [EvidenceResponse.model_validate(row) for row in repository.list_evidence(db, run_id=run_id)]


def get_reading_progress(
    session_factory: Callable[[], Session], *, caller_id: UUID, run_id: UUID,
    expected_plan_id: UUID, expected_plan_version: int, iteration: int,
) -> ReadingProgress:
    with session_factory() as db, db.begin():
        runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        return _read_progress(
            db, caller_id=caller_id, run_id=run_id, expected_plan_id=expected_plan_id,
            expected_plan_version=expected_plan_version, iteration=iteration,
        )


def _read_progress(
    db: Session, *, caller_id: UUID, run_id: UUID, expected_plan_id: UUID,
    expected_plan_version: int, iteration: int,
    search_progress: SearchProgress | None = None,
) -> ReadingProgress:
    handoff = screening.get_reading_handoff(
        db, caller_id=caller_id, run_id=run_id, expected_plan_id=expected_plan_id,
        expected_plan_version=expected_plan_version,
    )
    progress = search_progress or search.read_search_progress(
        db, caller_id=caller_id, run_id=run_id, plan_id=expected_plan_id, iteration=iteration,
    )
    if progress.in_flight:
        raise ReadingBlocked("reading_search_busy")
    if progress.status not in (SearchStatus.COMPLETED, SearchStatus.PARTIAL):
        raise ReadingBlocked("reading_search_incomplete")
    saved = repository.list_results(
        db, run_id=run_id, plan_id=expected_plan_id,
        decision_ids=[item.screening_decision_id for item in handoff.included],
    )
    pending = []
    results = []
    for item in handoff.included:
        result = saved.get((item.candidate_id, item.screening_decision_id))
        if result is None:
            pending.append(item)
        else:
            results.append(result)
    return ReadingProgress(handoff.undecided_count, tuple(pending), tuple(results))


def read_gap_inputs(
    db: Session, *, caller_id: UUID, run_id: UUID,
    expected_plan_id: UUID, expected_plan_version: int, search_iteration: int,
    search_progress: SearchProgress | None = None,
) -> GapInputs:
    progress = _read_progress(
        db, caller_id=caller_id, run_id=run_id, expected_plan_id=expected_plan_id,
        expected_plan_version=expected_plan_version, iteration=search_iteration, search_progress=search_progress,
    )
    results = {item.id: item for item in progress.results}
    for result in results.values():
        if (
            result.plan_version != expected_plan_version
            or (result.status == "completed") != bool(result.evidence_ids)
        ):
            raise ReadingConflict(f"Invalid Reading batch {result.id}.")

    evidence = []
    for row in repository.evidence_for_results(db, list(results)):
        result = results[row.reading_result_id]
        if (
            (row.run_id, row.plan_id, row.plan_version, row.candidate_id, row.source_hash)
            != (run_id, expected_plan_id, expected_plan_version, result.candidate_id, result.source_hash)
            or row.verification_status != "source_verified"
            or not isinstance(row.subquestion_ids, list) or not row.subquestion_ids
            or any(not isinstance(item, str) or not item.strip() for item in row.subquestion_ids)
        ):
            raise ReadingConflict(f"Invalid evidence {row.id} in Reading batch {result.id}.")
        evidence.append(GapEvidence(
            row.id, result.id, result.candidate_id, result.screening_decision_id,
            tuple(sorted(set(row.subquestion_ids))), row.source_hash,
        ))
    return GapInputs(progress, tuple(sorted(evidence, key=lambda item: item.evidence_id)))


async def read_candidate_for_workflow(
    session_factory: Callable[[], Session], *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
    expected_plan_id: UUID, expected_plan_version: int, expected_screening_decision_id: UUID,
    provider: FullTextProvider, agent: ReadingAgent,
) -> ReadingResultRef:
    def current_target(db: Session) -> ReadingTarget:
        target = _target(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
        if (target.plan_id, target.plan_version, target.screening_id) != (
            expected_plan_id, expected_plan_version, expected_screening_decision_id,
        ):
            raise ReadingConflict("The approved plan or Screening decision changed.")
        return target

    def existing_result(db: Session) -> ReadingResultRef | None:
        return repository.list_results(
            db, run_id=run_id, plan_id=expected_plan_id, decision_ids=[expected_screening_decision_id],
        ).get((candidate_id, expected_screening_decision_id))

    def load() -> tuple[ReadingTarget, ReadingResultRef | None]:
        with session_factory() as db, db.begin():
            return current_target(db), existing_result(db)

    target, existing = await run_in_threadpool(load)
    if existing is not None:
        return existing

    missing_code: MissingCode | None = None
    missing_reason = None
    verified = []
    try:
        source = await run_in_threadpool(_read, provider, target, candidate_id)
    except FullTextError as error:
        if error.code != "full_text_unavailable":
            raise
        source = None
        missing_code = "full_text_unavailable"
        missing_reason = "The source did not provide readable full text."
    else:
        verified, missing_reason = await _prepare_proposal(target, source, agent)
        if missing_reason is not None:
            missing_code = "no_matching_evidence"

    def save() -> ReadingResultRef:
        with session_factory() as db, db.begin():
            if current_target(db) != target:
                raise ReadingConflict("Run, source identity or Screening changed during Reading.")
            existing = existing_result(db)
            if existing is not None:
                return existing
            row = repository.insert_result(db, ReadingResult(
                run_id=run_id, candidate_id=candidate_id, plan_id=target.plan_id,
                plan_version=target.plan_version, screening_decision_id=target.screening_id,
                status="missing" if missing_code else "completed",
                missing_code=missing_code, missing_reason=missing_reason,
                source_hash=source.source_hash if source is not None else None,
            ))
            evidence_ids = tuple(
                _insert_verified(
                    db, run_id, target, source, locator, excerpt,
                    reading_result_id=row.id, subquestion_ids=ids,
                ).id
                for locator, excerpt, ids in verified
            ) if source is not None else ()
            return repository.result_ref(row, evidence_ids)

    return await run_in_threadpool(save)


def get_reading_result(
    db: Session, *, caller_id: UUID, run_id: UUID, result_id: UUID,
) -> ReadingResultRef | None:
    runs.get_run(db, caller_id=caller_id, run_id=run_id)
    return repository.get_result(db, run_id=run_id, result_id=result_id)

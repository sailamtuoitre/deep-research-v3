import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from logging import getLogger
from typing import Literal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.module_Approval.domain import ApprovalConflict
from app.module_Approval.a1_queries import get_approved_plan
from app.module_planning.schemas import PlanResponse
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus
from app.module_search import service as search
from app.shared.llm import LLMResult

from . import repository
from .agent import CriterionRef, FixedScreeningAgent, ScreeningAgent, ScreeningContext, ScreeningProposal, validate_screening
from .domain import (
    CandidateNotFound, Decision, DecisionMarker, IncludedCandidate, ScreeningConflict, ScreeningHandoff, StaleContext,
    StaleRunOrPlan, StaleScreeningContext, approved_criteria,
)
from .models import ScreeningDecision
from .schemas import AgentDecisionResponse, CriteriaResponse, DecisionCreate, DecisionResponse


logger = getLogger(__name__)
DEFAULT_MAX_ABSTRACT_CHARS = 3000


@dataclass(frozen=True)
class _ScreeningSnapshot:
    run_version: int
    plan_id: UUID
    plan_version: int
    latest_decision_version: int
    latest_decision_source: str | None
    context: ScreeningContext


def _candidate_plan_id(db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID) -> UUID:
    plan_id = search.find_candidate_plan(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    if plan_id is None:
        raise CandidateNotFound("Candidate not found.")
    return plan_id


def get_criteria(db: Session, *, caller_id: UUID, run_id: UUID) -> CriteriaResponse:
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id)
    plan = get_approved_plan(db, run=run)
    return CriteriaResponse(
        plan_id=plan.id, plan_version=plan.version, criteria=approved_criteria(plan.criteria),
    )


def record_decision(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID, request: DecisionCreate,
) -> DecisionResponse:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        candidate_plan_id = _candidate_plan_id(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
        plan = _screening_plan(db, run, candidate_plan_id)
        row = _insert_decision(db, caller_id=caller_id, candidate_id=candidate_id, request=request,
                      criteria=approved_criteria(plan.criteria))
        return DecisionResponse.model_validate(row)


def _screening_plan(db: Session, run: Run, candidate_plan_id: UUID) -> PlanResponse:
    if run.status != RunStatus.SEARCHING:
        raise ScreeningConflict("Screening requires candidates from Search.")
    plan = get_approved_plan(db, run=run)
    if candidate_plan_id != plan.id:
        raise ScreeningConflict("Candidate does not belong to the current approved plan.")
    return plan


def _insert_decision(
    db: Session, *, caller_id: UUID, candidate_id: UUID, request: DecisionCreate | ScreeningProposal,
    criteria: dict[str, str], source: str = "manual", prompt_version: str | None = None,
    model: str | None = None, version: int | None = None,
) -> ScreeningDecision:
    if any(criterion_id not in criteria for criterion_id in request.criterion_ids):
        raise ScreeningConflict("All criterion IDs must belong to the current approved plan.")
    return repository.insert_decision(
        db, candidate_id=candidate_id, decision=Decision(request.decision).value,
        criterion_ids=list(dict.fromkeys(request.criterion_ids)), reason=request.reason,
        actor_id=caller_id, source=source, prompt_version=prompt_version, model=model, version=version,
    )


def _agent_snapshot(
    db: Session, caller_id: UUID, run_id: UUID, candidate_id: UUID,
    max_abstract_chars: int = DEFAULT_MAX_ABSTRACT_CHARS,
) -> _ScreeningSnapshot:
    # Dùng cùng khóa run khi đọc và ghi để lấy context và marker nhất quán.
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
    candidate = search.get_candidate_text(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    if candidate is None:
        raise CandidateNotFound("Candidate not found.")
    if run.status != RunStatus.SEARCHING:
        raise StaleRunOrPlan("Screening requires an active Search run.")
    criteria = get_criteria(db, caller_id=caller_id, run_id=run_id)
    if candidate.plan_id != criteria.plan_id:
        raise StaleRunOrPlan("Candidate does not belong to the current approved plan.")
    latest = repository.get_latest_decision(db, candidate_id=candidate_id)
    return _ScreeningSnapshot(
        run_version=run.state_version, plan_id=criteria.plan_id, plan_version=criteria.plan_version,
        latest_decision_version=latest.version if latest else 0,
        latest_decision_source=latest.source if latest else None,
        context=ScreeningContext(
            candidate_id=candidate_id, title=candidate.title,
            abstract=candidate.abstract[:max_abstract_chars] if candidate.abstract is not None else None,
            criteria=[CriterionRef(id=key, text=text) for key, text in criteria.criteria.items()],
        ),
    )


def _marker(snapshot: _ScreeningSnapshot) -> DecisionMarker:
    return DecisionMarker(snapshot.plan_id, snapshot.latest_decision_version)


def _approved_screening_plan(
    db: Session, *, caller_id: UUID, run_id: UUID, plan_id: UUID | None,
) -> PlanResponse:
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id)
    plan = get_approved_plan(db, run=run)
    if run.status != RunStatus.SEARCHING or (plan_id is not None and plan.id != plan_id):
        raise StaleRunOrPlan("The requested plan is no longer active for Screening.")
    return plan


def list_undecided(
    db: Session, *, caller_id: UUID, run_id: UUID, plan_id: UUID | None = None,
) -> list[UUID]:
    with db.begin():
        plan = _approved_screening_plan(db, caller_id=caller_id, run_id=run_id, plan_id=plan_id)
        return repository.list_undecided(db, plan_id=plan.id)


def count_undecided(
    db: Session, *, caller_id: UUID, run_id: UUID, plan_id: UUID | None = None,
) -> int:
    with db.begin():
        plan = _approved_screening_plan(db, caller_id=caller_id, run_id=run_id, plan_id=plan_id)
        return repository.count_undecided(db, plan_id=plan.id)


def count_plan_candidates(
    db: Session, *, caller_id: UUID, run_id: UUID, plan_id: UUID,
) -> int:
    with db.begin():
        candidates = search.list_candidates(db, caller_id=caller_id, run_id=run_id)
        return sum(candidate.plan_id == plan_id for candidate in candidates)


def build_agent_context(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
    max_abstract_chars: int = DEFAULT_MAX_ABSTRACT_CHARS,
) -> tuple[ScreeningContext, DecisionMarker]:
    with db.begin():
        snapshot = _agent_snapshot(db, caller_id, run_id, candidate_id, max_abstract_chars)
        return snapshot.context, _marker(snapshot)


def record_agent_decision(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
    marker: DecisionMarker, proposal: ScreeningProposal, source: Literal["agent", "rule"] = "agent",
    prompt_version: str | None = None, model: str | None = None, latency_ms: int | None = None,
) -> AgentDecisionResponse:
    try:
        with db.begin():
            try:
                current = _agent_snapshot(db, caller_id, run_id, candidate_id)
            except (CandidateNotFound, ApprovalConflict, ScreeningConflict) as error:
                raise StaleRunOrPlan("The run or approved plan changed during Screening.") from error
            if current.plan_id != marker.plan_id:
                raise StaleRunOrPlan("The approved plan changed during Screening.")
            if (
                current.latest_decision_version != marker.latest_version
                or current.latest_decision_source == "manual"
            ):
                raise StaleScreeningContext("The candidate already has a newer or manual decision.")

            validate_screening(proposal, current.context)
            if source == "rule":
                if (
                    (current.context.abstract or "").strip() or proposal.decision != "uncertain"
                    or proposal.criterion_ids or proposal.reason != "abstract_missing"
                    or prompt_version is not None or model is not None
                ):
                    raise ScreeningConflict("Invalid missing-abstract decision.")
            elif source != "agent" or not prompt_version or not model:
                raise ScreeningConflict("Agent decisions require model and prompt provenance.")

            with db.begin_nested():
                row = _insert_decision(
                    db, caller_id=caller_id, candidate_id=candidate_id, request=proposal,
                    criteria={item.id: item.text for item in current.context.criteria},
                    source=source, prompt_version=prompt_version, model=model,
                    version=marker.latest_version + 1,
                )
            response = AgentDecisionResponse.model_validate(row)
    except IntegrityError as error:
        diagnostic = getattr(error.orig, "diag", None)
        if (
            getattr(error.orig, "sqlstate", None) == "23505"
            and getattr(diagnostic, "constraint_name", None) == "screening_decisions_candidate_id_version_key"
        ):
            raise StaleScreeningContext("A decision version was assigned concurrently.") from error
        raise

    if latency_ms is not None:
        logger.info(
            "Screening decision recorded run_id=%s candidate_id=%s prompt_version=%s model=%s latency_ms=%d",
            run_id, candidate_id, prompt_version, model, latency_ms,
        )
    return response



def _read_agent_snapshot(
    session_factory: Callable[[], Session], caller_id: UUID, run_id: UUID, candidate_id: UUID,
) -> _ScreeningSnapshot:
    with session_factory() as db, db.begin():
        return _agent_snapshot(db, caller_id, run_id, candidate_id)


def _record_agent_proposal(
    session_factory: Callable[[], Session], caller_id: UUID, run_id: UUID, candidate_id: UUID,
    snapshot: _ScreeningSnapshot, result: LLMResult[ScreeningProposal], prompt_version: str,
) -> AgentDecisionResponse:
    with session_factory() as db, db.begin():
        try:
            current = _agent_snapshot(db, caller_id, run_id, candidate_id)
        except (runs.RunNotFound, CandidateNotFound, ApprovalConflict, ScreeningConflict) as error:
            raise StaleContext("Screening context changed while the agent was running.") from error
        if current != snapshot:
            raise StaleContext("Screening context changed while the agent was running.")
        row = _insert_decision(
            db, caller_id=caller_id, candidate_id=candidate_id, request=result.output,
            criteria={item.id: item.text for item in current.context.criteria},
            source="agent", prompt_version=prompt_version, model=result.model,
        )
        return AgentDecisionResponse.model_validate(row)


async def screen_candidate(
    session_factory: Callable[[], Session], *, agent: ScreeningAgent | FixedScreeningAgent, caller_id: UUID,
    run_id: UUID, candidate_id: UUID,
) -> AgentDecisionResponse:
    """Build context, await the agent without a DB session, and commit only if still current."""
    snapshot = await asyncio.to_thread(_read_agent_snapshot, session_factory, caller_id, run_id, candidate_id)
    result = await agent.propose(snapshot.context.model_copy(deep=True))
    return await asyncio.to_thread(
        _record_agent_proposal, session_factory, caller_id, run_id, candidate_id, snapshot, result, agent.prompt_version,
    )


def list_decisions(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
) -> list[DecisionResponse]:
    _candidate_plan_id(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    rows = repository.list_decisions(db, candidate_id=candidate_id)
    return [DecisionResponse.model_validate(row) for row in rows]


def get_latest_decision(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
) -> DecisionResponse | None:
    _candidate_plan_id(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    row = repository.get_latest_decision(db, candidate_id=candidate_id)
    return DecisionResponse.model_validate(row) if row is not None else None


def get_reading_handoff(
    db: Session, *, caller_id: UUID, run_id: UUID, expected_plan_id: UUID, expected_plan_version: int,
) -> ScreeningHandoff:
    """Read current decisions in the caller transaction after it locks the run."""
    plan = _approved_screening_plan(db, caller_id=caller_id, run_id=run_id, plan_id=expected_plan_id)
    if plan.version != expected_plan_version:
        raise StaleRunOrPlan("The approved plan version changed.")
    candidate_ids = [
        candidate.id for candidate in search.list_candidates(db, caller_id=caller_id, run_id=run_id)
        if candidate.plan_id == plan.id
    ]
    decisions = repository.list_latest_decisions(db, candidate_ids)
    return ScreeningHandoff(
        undecided_count=len(candidate_ids) - len(decisions),
        included=tuple(
            IncludedCandidate(row.candidate_id, row.id) for row in decisions if row.decision == Decision.INCLUDE
        ),
    )

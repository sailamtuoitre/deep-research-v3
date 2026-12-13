import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.domain import ApprovalConflict
from app.module_Approval.service import get_approved_plan
from app.module_planning.schemas import PlanResponse
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus
from app.module_search import service as search
from app.shared.llm import LLMResult

from . import repository
from .agent import CriterionRef, FixedScreeningAgent, ScreeningAgent, ScreeningContext, ScreeningProposal
from .domain import CandidateNotFound, Decision, ScreeningConflict, StaleContext, approved_criteria
from .models import ScreeningDecision
from .schemas import AgentDecisionResponse, CriteriaResponse, DecisionCreate, DecisionResponse


@dataclass(frozen=True)
class _ScreeningSnapshot:
    run_version: int
    plan_id: UUID
    plan_version: int
    latest_decision_id: UUID | None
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
        row = _record(db, caller_id=caller_id, candidate_id=candidate_id, request=request,
                      criteria=approved_criteria(plan.criteria))
        return DecisionResponse.model_validate(row)


def _screening_plan(db: Session, run: Run, candidate_plan_id: UUID) -> PlanResponse:
    if run.status != RunStatus.SEARCHING:
        raise ScreeningConflict("Screening requires candidates from Search.")
    plan = get_approved_plan(db, run=run)
    if candidate_plan_id != plan.id:
        raise ScreeningConflict("Candidate does not belong to the current approved plan.")
    return plan


def _record(
    db: Session, *, caller_id: UUID, candidate_id: UUID, request: DecisionCreate | ScreeningProposal,
    criteria: dict[str, str], source: str = "manual", prompt_version: str | None = None,
    model: str | None = None,
) -> ScreeningDecision:
    if any(criterion_id not in criteria for criterion_id in request.criterion_ids):
        raise ScreeningConflict("All criterion IDs must belong to the current approved plan.")
    return repository.insert_decision(
        db, candidate_id=candidate_id, decision=Decision(request.decision).value,
        criterion_ids=list(dict.fromkeys(request.criterion_ids)), reason=request.reason,
        actor_id=caller_id, source=source, prompt_version=prompt_version, model=model,
    )


def _agent_snapshot(db: Session, caller_id: UUID, run_id: UUID, candidate_id: UUID) -> _ScreeningSnapshot:
    # Dùng cùng khóa run khi đọc và ghi để lấy context và marker nhất quán.
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
    candidate = search.get_candidate(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    if candidate is None:
        raise CandidateNotFound("Candidate not found.")
    plan = _screening_plan(db, run, candidate.plan_id)
    latest = repository.get_latest_decision(db, candidate_id=candidate_id)
    return _ScreeningSnapshot(
        run_version=run.state_version, plan_id=plan.id, plan_version=plan.version,
        latest_decision_id=latest.id if latest else None,
        context=ScreeningContext(
            candidate_id=candidate_id, title=candidate.paper.title,
            abstract=None,
            criteria=[CriterionRef(id=key, text=text) for key, text in approved_criteria(plan.criteria).items()],
        ),
    )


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
        row = _record(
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

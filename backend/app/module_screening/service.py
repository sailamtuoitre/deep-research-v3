from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.service import get_approved_plan
from app.module_runs import service as runs
from app.module_runs.domain import RunStatus
from app.module_search import service as search

from . import repository
from .domain import CandidateNotFound, ScreeningConflict, approved_criteria
from .schemas import CriteriaResponse, DecisionCreate, DecisionResponse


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
        if run.status != RunStatus.SEARCHING:
            raise ScreeningConflict("Screening requires candidates from Search.")
        plan = get_approved_plan(db, run=run)
        if candidate_plan_id != plan.id:
            raise ScreeningConflict("Candidate does not belong to the current approved plan.")
        criteria = approved_criteria(plan.criteria)
        if any(criterion_id not in criteria for criterion_id in request.criterion_ids):
            raise ScreeningConflict("All criterion IDs must belong to the current approved plan.")
        row = repository.insert_decision(
            db, candidate_id=candidate_id, decision=request.decision.value,
            criterion_ids=list(dict.fromkeys(request.criterion_ids)),
            reason=request.reason, actor_id=caller_id,
        )
        return DecisionResponse.model_validate(row)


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

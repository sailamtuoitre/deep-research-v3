from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.domain import ApprovalConflict
from app.module_Approval.service import get_approved_plan
from app.module_planning import service as planning
from app.module_runs import service as runs
from app.module_runs.domain import RunStatus

from . import repository
from .domain import IdentityConflict, SearchConflict, SearchProviderError
from .models import SearchAttempt
from .ports import SearchSourcePort
from .schemas import AttemptResponse, CandidateResponse


def execute_search(
    db: Session, *, caller_id: UUID, run_id: UUID, sources: dict[str, SearchSourcePort],
) -> list[AttemptResponse]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        if run.status not in (RunStatus.READY_FOR_SEARCH, RunStatus.SEARCHING):
            raise SearchConflict("Run must pass A1 before Search.")
        plan = get_approved_plan(db, run=run)
        if not plan.queries or any(not query.strip() for query in plan.queries):
            raise SearchConflict("The approved plan must contain non-empty queries.")
        if not plan.sources or any(source not in sources for source in plan.sources):
            raise SearchConflict("The approved plan must specify supported sources.")
        if run.status == RunStatus.READY_FOR_SEARCH:
            runs.record_search_started(db, run=run, plan_version=plan.version)
            run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)

    responses = []
    for source in dict.fromkeys(plan.sources):
        for query in dict.fromkeys(plan.queries):
            with db.begin():
                if not _is_current(db, caller_id, run_id, run.state_version, plan.id):
                    if not responses:
                        raise SearchConflict("Run or approved plan changed before Search started.")
                    return responses
                attempt_id = repository.insert_attempt(
                    db, plan_id=plan.id, source=source, query=query,
                ).id

            try:
                hits = sources[source].search(query)
                error_code = None
            except SearchProviderError as error:
                hits = []
                error_code = error.code

            with db.begin():
                current = _is_current(db, caller_id, run_id, run.state_version, plan.id)
                attempt = db.get_one(SearchAttempt, attempt_id)
                if not current:
                    attempt.status = "superseded"
                    attempt.error_code = "stale_plan_or_run"
                else:
                    if error_code is None:
                        try:
                            with db.begin_nested():
                                repository.store_hits(db, attempt=attempt, hits=hits)
                        except IdentityConflict:
                            error_code = "identity_conflict"
                    attempt.status = "succeeded" if error_code is None else "failed"
                    attempt.error_code = error_code
                    attempt.result_count = len(hits) if error_code is None else None
                attempt.finished_at = datetime.now(timezone.utc)
                responses.append(AttemptResponse.model_validate(attempt))
            if not current:
                return responses
    return responses


def _is_current(db: Session, caller_id: UUID, run_id: UUID, version: int, plan_id: UUID) -> bool:
    try:
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        return (
            run.status == RunStatus.SEARCHING
            and run.state_version == version
            and get_approved_plan(db, run=run).id == plan_id
        )
    except (runs.RunNotFound, ApprovalConflict):
        return False


def list_attempts(db: Session, *, caller_id: UUID, run_id: UUID) -> list[AttemptResponse]:
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    rows = repository.list_attempts(db, plan_ids=[plan.id for plan in plans])
    return [AttemptResponse.model_validate(row) for row in rows]


def list_candidates(db: Session, *, caller_id: UUID, run_id: UUID) -> list[CandidateResponse]:
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    rows = repository.list_candidates(db, plan_ids=[plan.id for plan in plans])
    return [CandidateResponse.model_validate(row) for row in rows]

def find_candidate_plan(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
) -> UUID | None:
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    return repository.find_candidate_plan(db, candidate_id=candidate_id, plan_ids=[plan.id for plan in plans])


def get_candidate(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
) -> CandidateResponse | None:
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    candidate = repository.find_candidate(db, candidate_id=candidate_id, plan_ids=[plan.id for plan in plans])
    return CandidateResponse.model_validate(candidate) if candidate is not None else None

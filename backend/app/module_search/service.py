from datetime import datetime, timezone
from typing import NamedTuple
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.module_Approval.domain import ApprovalConflict
from app.module_Approval.a1_queries import get_approved_plan
from app.module_planning import service as planning
from app.module_planning.schemas import PlanResponse
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus

from . import repository
from .domain import (
    AttemptStatus, IdentityConflict, SearchConflict, SearchPair, SearchProgress, SearchProviderError,
    build_progress, source_pairs,
)
from .models import SearchAttempt
from .ports import SearchSourcePort
from .schemas import AttemptResponse, CandidateResponse


class SearchBusyConflict(SearchConflict):
    """Another Search attempt already owns this pair."""


def get_search_progress(
    db: Session, *, caller_id: UUID, run_id: UUID,
    plan_id: UUID | None = None, iteration: int = repository.SEARCH_ITERATION,
) -> SearchProgress:
    with db.begin():
        return read_search_progress(db, caller_id=caller_id, run_id=run_id, plan_id=plan_id, iteration=iteration)


def read_search_progress(
    db: Session, *, caller_id: UUID, run_id: UUID,
    plan_id: UUID | None = None, iteration: int = repository.SEARCH_ITERATION,
) -> SearchProgress:
    if plan_id is None:
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan = get_approved_plan(db, run=run)
    else:
        plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
        plan = next((item for item in plans if item.id == plan_id), None)
        if plan is None:
            raise SearchConflict("Search plan does not belong to this run.")
    return build_progress(
        source_pairs(plan.queries, plan.sources),
        repository.attempt_facts(db, plan_id=plan.id, iteration=iteration),
    )


def count_attempted_rounds(db: Session, *, caller_id: UUID, run_id: UUID, plan_id: UUID) -> int:
    if not any(plan.id == plan_id for plan in planning.list_plans(db, caller_id=caller_id, run_id=run_id)):
        raise SearchConflict("Search plan does not belong to this run.")
    return repository.count_attempted_rounds(db, plan_id=plan_id)


def reap_interrupted(
    db: Session, *, caller_id: UUID, run_id: UUID, plan_id: UUID, iteration: int,
) -> int:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        _require_approved_plan(db, run, expected_plan_id=plan_id)
        return repository.mark_interrupted(db, plan_id=plan_id, iteration=iteration)


def _require_approved_plan(db: Session, run: Run, *, expected_plan_id: UUID | None) -> PlanResponse:
    if run.status not in (RunStatus.READY_FOR_SEARCH, RunStatus.SEARCHING):
        raise SearchConflict("Run must pass A1 before Search.")
    plan = get_approved_plan(db, run=run)
    if expected_plan_id is not None and plan.id != expected_plan_id:
        raise SearchConflict("The approved plan changed before Search.")
    return plan


def execute_search(
    db: Session, *, caller_id: UUID, run_id: UUID, sources: dict[str, SearchSourcePort],
    iteration: int = repository.SEARCH_ITERATION, only: frozenset[SearchPair] | None = None,
    expected_plan_id: UUID | None = None,
) -> list[AttemptResponse]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan = _require_approved_plan(db, run, expected_plan_id=expected_plan_id)
        if not plan.sources or any(source not in sources for source in plan.sources):
            raise SearchConflict("The approved plan must specify supported sources.")
        source_queries = source_pairs(plan.queries, plan.sources)
        if not source_queries or any(not pair.query.strip() for pair in source_queries):
            raise SearchConflict("The approved plan must contain non-empty queries.")
        if any(pair.source not in plan.sources for pair in source_queries):
            raise SearchConflict("An approved query refers to a source outside its plan.")
        if only is not None:
            source_queries = [pair for pair in source_queries if pair in only]
        if not source_queries:
            return []
        if run.status == RunStatus.READY_FOR_SEARCH:
            runs.record_search_started(db, run=run, plan_version=plan.version)
            run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)

    responses = []
    for pair in source_queries:
        source, query = pair.source, pair.query
        try:
            with db.begin():
                if not _is_current(db, caller_id, run_id, run.state_version, plan.id):
                    if not responses:
                        raise SearchConflict("Run or approved plan changed before Search started.")
                    return responses
                if only is not None:
                    progress = build_progress(
                        [pair], repository.attempt_facts(db, plan_id=plan.id, iteration=iteration),
                    )
                    if pair in progress.in_flight:
                        raise SearchBusyConflict("A Search attempt is already running for this pair.")
                    if pair not in progress.pending:
                        continue
                attempt_id = repository.insert_attempt(
                    db, plan_id=plan.id, source=source, query=query, iteration=iteration,
                ).id
        except IntegrityError as error:
            diagnostic = getattr(error.orig, "diag", None)
            if (
                getattr(error.orig, "sqlstate", None) == "23505"
                and getattr(diagnostic, "constraint_name", None) == repository.RUNNING_ATTEMPT_INDEX
            ):
                raise SearchBusyConflict("A Search attempt is already running for this pair.") from error
            raise

        try:
            hits = sources[source].search(query)
            error_code = None
        except SearchProviderError as error:
            hits = []
            error_code = error.code

        with db.begin():
            current = _is_current(db, caller_id, run_id, run.state_version, plan.id)
            attempt = db.get_one(SearchAttempt, attempt_id)
            if attempt.status != AttemptStatus.RUNNING:
                responses.append(AttemptResponse.model_validate(attempt))
                return responses
            if not current:
                attempt.status = AttemptStatus.SUPERSEDED.value
                attempt.error_code = "stale_plan_or_run"
            else:
                if error_code is None:
                    try:
                        with db.begin_nested():
                            repository.store_hits(db, attempt=attempt, hits=hits)
                    except IdentityConflict:
                        error_code = "identity_conflict"
                outcome = AttemptStatus.SUCCEEDED if error_code is None else AttemptStatus.FAILED
                attempt.status = outcome.value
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


class CandidateText(NamedTuple):
    title: str
    abstract: str | None
    plan_id: UUID


def get_candidate_text(
    db: Session, *, caller_id: UUID, run_id: UUID, candidate_id: UUID,
) -> CandidateText | None:
    """Read text for a run-owned candidate within the caller's transaction."""
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    row = repository.find_candidate(db, candidate_id=candidate_id, plan_ids=[plan.id for plan in plans])
    if row is None:
        return None
    return CandidateText(row.paper.title, row.paper.abstract, row.plan_id)

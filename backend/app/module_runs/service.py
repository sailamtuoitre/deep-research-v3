from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import domain
from .models import ResearchRun
from .repository import (
    append_run_event,
    find_run,
    insert_run_with_event,
    update_run_for_plan,
    update_run_status,
)


class RunNotFound(LookupError):
    """Không tìm thấy research run theo ID."""

def create_run(
    db: Session,
    *,
    caller_id: UUID,
    question: str,
) -> UUID:
    question = domain.validate_research_question(question)

    with db.begin():
        run_id = insert_run_with_event(
            db,
            owner_id=caller_id,
            question=question,
            status=domain.RunStatus.CREATED,
        )

    return run_id


def get_run(
    db: Session, *, caller_id: UUID, run_id: UUID, for_update: bool = False
) -> domain.Run:
    run = find_run(db, owner_id=caller_id, run_id=run_id, for_update=for_update)
    if run is None:
        raise RunNotFound(f"Không tìm thấy run {run_id}.")
    return run


def record_plan_ready(db: Session, *, run: domain.Run, plan_version: int) -> None:
    """Ghi trạng thái và event của run trong giao dịch tạo plan."""
    next_status = domain.plan_ready_for_a1(run.status)
    update_run_for_plan(db, run=run, plan_version=plan_version, next_status=next_status)


def record_a1_decision(
    db: Session, *, run: domain.Run, decision: str, plan_version: int,
    approval_id: UUID, snapshot_id: UUID, actor_id: UUID,
) -> None:
    """Apply an A1 decision after Approval has verified the locked run and snapshot."""
    if run.status != domain.RunStatus.PENDING_A1:
        raise domain.RunRuleViolation("Run must be pending A1.")
    next_status, event_type = {
        "approve": (domain.RunStatus.READY_FOR_SEARCH, "a1_approved"),
        "request_revision": (domain.RunStatus.PLAN_REVISION_REQUESTED, "a1_revision_requested"),
        "reject": (domain.RunStatus.CANCELLED, "a1_rejected"),
    }[decision]
    update_run_status(db, run_id=run.id, status=next_status)
    append_run_event(
        db, run_id=run.id, event_type=event_type, stage=run.stage, actor_id=actor_id,
        payload={
            "plan_version": plan_version,
            "approval_id": str(approval_id),
            "snapshot_id": str(snapshot_id),
        },
    )


def record_search_started(db: Session, *, run: domain.Run, plan_version: int) -> None:
    next_status = domain.start_search(run.status)
    update_run_status(db, run_id=run.id, status=next_status)
    row = db.get_one(ResearchRun, run.id)
    row.stage = "search"
    append_run_event(
        db, run_id=run.id, event_type="search_started", stage="search",
        actor_id=run.owner_id, payload={"plan_version": plan_version},
    )

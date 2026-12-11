from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import domain
from .models import ResearchRun
from .repository import find_run, insert_run_with_event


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


def get_run(db: Session, *, caller_id: UUID, run_id: UUID) -> domain.Run:
    run = find_run(db, owner_id=caller_id, run_id=run_id)
    if run is None:
        raise RunNotFound(f"Không tìm thấy run {run_id}.")
    return run


def approve_run_a1(
    db: Session,
    *,
    run_id: int,
    requested_plan_version: int,
) -> domain.RunStatus:
    with db.begin():
        # Khóa hàng để hai request không cùng duyệt một run.
        stmt = (
            select(ResearchRun)
            .where(ResearchRun.id == run_id)
            .with_for_update()
        )
        run = db.execute(stmt).scalar_one_or_none()

        if run is None:
            raise RunNotFound(f"Không tìm thấy run {run_id}.")

        next_status = domain.approve_a1(
            domain.RunStatus(run.status),
            current_plan_version=run.current_plan_version,
            requested_plan_version=requested_plan_version,
        )

        run.approved_plan_version = requested_plan_version
        run.status = next_status.value

    return next_status

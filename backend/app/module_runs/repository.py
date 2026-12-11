from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .domain import Run, RunStatus
from .models import ResearchRun, RunEvent


def insert_run_with_event(
    db: Session,
    *,
    owner_id: UUID,
    question: str,
    status: RunStatus,
) -> UUID:
    """Ghi run và sự kiện đầu tiên trong transaction do service quản lý."""
    run = ResearchRun(owner_id=owner_id, question=question, status=status.value)
    db.add(run)
    db.flush()

    db.add(
        RunEvent(
            run_id=run.id,
            sequence=1,
            event_type="run_created",
            actor_id=owner_id,
        )
    )
    db.flush()
    return run.id


def find_run(
    db: Session, *, owner_id: UUID, run_id: UUID, for_update: bool = False
) -> Run | None:
    """Đọc run thuộc owner và chuyển ORM thành đối tượng nghiệp vụ."""
    stmt = select(ResearchRun).where(
        ResearchRun.id == run_id, ResearchRun.owner_id == owner_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = db.execute(stmt).scalar_one_or_none()
    if row is None:
        return None

    return Run(
        id=row.id,
        owner_id=row.owner_id,
        question=row.question,
        status=RunStatus(row.status),
        stage=row.stage,
        state_version=row.state_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def update_run_for_plan(
    db: Session, *, run: Run, plan_version: int, next_status: RunStatus
) -> None:
    """Cập nhật run và event trong giao dịch đang giữ khóa run."""
    row = db.get_one(ResearchRun, run.id)
    row.status = next_status.value
    row.stage = "planning"
    append_run_event(
        db, run_id=run.id, event_type="plan_created", stage=row.stage,
        actor_id=run.owner_id, payload={"plan_version": plan_version},
    )


def update_run_status(db: Session, *, run_id: UUID, status: RunStatus) -> None:
    row = db.get_one(ResearchRun, run_id)
    row.status = status.value


def append_run_event(
    db: Session, *, run_id: UUID, event_type: str, stage: str | None,
    actor_id: UUID, payload: dict[str, str | int],
) -> None:
    """Ghi event khi transaction đang giữ khóa run."""
    last_sequence = db.scalar(
        select(func.max(RunEvent.sequence)).where(RunEvent.run_id == run_id)
    )
    db.add(
        RunEvent(
            run_id=run_id,
            sequence=(last_sequence or 0) + 1,
            event_type=event_type,
            stage=stage,
            actor_id=actor_id,
            payload=payload,
        )
    )

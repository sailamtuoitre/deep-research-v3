from uuid import UUID

from sqlalchemy import select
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


def find_run(db: Session, *, owner_id: UUID, run_id: UUID) -> Run | None:
    """Đọc run thuộc owner và chuyển ORM thành đối tượng nghiệp vụ."""
    stmt = select(ResearchRun).where(
        ResearchRun.id == run_id, ResearchRun.owner_id == owner_id
    )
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

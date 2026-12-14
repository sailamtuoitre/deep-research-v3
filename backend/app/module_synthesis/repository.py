from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ResearchFindings


def find_findings(db: Session, *, snapshot_id: UUID) -> ResearchFindings | None:
    return db.scalar(
        select(ResearchFindings).where(ResearchFindings.evidence_snapshot_id == snapshot_id)
    )


def insert_findings(db: Session, row: ResearchFindings) -> ResearchFindings:
    db.add(row)
    db.flush()
    return row


def list_findings(db: Session, *, run_id: UUID) -> list[ResearchFindings]:
    return list(db.scalars(
        select(ResearchFindings).where(ResearchFindings.run_id == run_id)
        .order_by(ResearchFindings.created_at, ResearchFindings.id)
    ))


def get_findings(db: Session, *, run_id: UUID, finding_id: UUID) -> ResearchFindings | None:
    return db.scalar(select(ResearchFindings).where(
        ResearchFindings.id == finding_id, ResearchFindings.run_id == run_id,
    ))

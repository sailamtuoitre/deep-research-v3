from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ResearchReport


def find_report(db: Session, *, run_id: UUID, version: int | None = None) -> ResearchReport | None:
    query = select(ResearchReport).where(ResearchReport.run_id == run_id)
    if version is not None:
        query = query.where(ResearchReport.version == version)
    return db.scalar(query.order_by(ResearchReport.version.desc()).limit(1))


def insert_report(db: Session, row: ResearchReport) -> ResearchReport:
    db.add(row)
    db.flush()
    return row

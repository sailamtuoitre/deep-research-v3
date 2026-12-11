from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import EvidenceRecord


def insert_evidence(db: Session, evidence: EvidenceRecord) -> EvidenceRecord:
    db.add(evidence)
    db.flush()
    return evidence


def list_evidence(db: Session, *, run_id: UUID) -> list[EvidenceRecord]:
    return list(db.scalars(
        select(EvidenceRecord).where(EvidenceRecord.run_id == run_id)
        .order_by(EvidenceRecord.created_at, EvidenceRecord.id)
    ))

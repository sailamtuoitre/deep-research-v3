from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domain import ReadingResultRef
from .models import EvidenceRecord, ReadingResult


def insert_evidence(db: Session, evidence: EvidenceRecord) -> EvidenceRecord:
    db.add(evidence)
    db.flush()
    return evidence


def list_evidence(db: Session, *, run_id: UUID) -> list[EvidenceRecord]:
    return list(db.scalars(
        select(EvidenceRecord).where(EvidenceRecord.run_id == run_id)
        .order_by(EvidenceRecord.created_at, EvidenceRecord.id)
    ))


def list_results(
    db: Session, *, run_id: UUID, plan_id: UUID, decision_ids: list[UUID],
) -> dict[tuple[UUID, UUID], ReadingResultRef]:
    return _results(db, ReadingResult.run_id == run_id, ReadingResult.plan_id == plan_id,
                    ReadingResult.screening_decision_id.in_(decision_ids))


def get_result(db: Session, *, run_id: UUID, result_id: UUID) -> ReadingResultRef | None:
    return next(iter(_results(db, ReadingResult.run_id == run_id, ReadingResult.id == result_id).values()), None)


def _results(db: Session, *filters) -> dict[tuple[UUID, UUID], ReadingResultRef]:
    rows = db.execute(
        select(ReadingResult, EvidenceRecord.id)
        .outerjoin(EvidenceRecord, EvidenceRecord.reading_result_id == ReadingResult.id)
        .where(*filters)
        .order_by(EvidenceRecord.created_at, EvidenceRecord.id)
    )
    results = {}
    evidence_ids = {}
    for result, evidence_id in rows:
        key = (result.candidate_id, result.screening_decision_id)
        results[key] = result
        if evidence_id is not None:
            evidence_ids.setdefault(key, []).append(evidence_id)
    return {
        key: result_ref(result, tuple(evidence_ids.get(key, ())))
        for key, result in results.items()
    }


def result_ref(row: ReadingResult, evidence_ids: tuple[UUID, ...]) -> ReadingResultRef:
    return ReadingResultRef(
        row.id, row.candidate_id, row.screening_decision_id, row.status,
        evidence_ids, row.missing_code, row.missing_reason, row.plan_version, row.source_hash,
    )


def insert_result(db: Session, result: ReadingResult) -> ReadingResult:
    db.add(result)
    db.flush()
    return result


def evidence_for_results(db: Session, result_ids: list[UUID]) -> list[EvidenceRecord]:
    return list(db.scalars(select(EvidenceRecord).where(EvidenceRecord.reading_result_id.in_(result_ids))))

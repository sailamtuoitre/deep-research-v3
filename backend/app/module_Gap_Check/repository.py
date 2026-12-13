from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import GapAssessment


def insert_assessment(db: Session, assessment: GapAssessment) -> GapAssessment:
    # The service holds the run lock while allocating the next iteration.
    latest = db.scalar(
        select(func.max(GapAssessment.iteration))
        .where(GapAssessment.plan_id == assessment.plan_id)
    )
    assessment.iteration = (latest or 0) + 1
    db.add(assessment)
    db.flush()
    return assessment


def list_assessments(db: Session, *, plan_ids: list[UUID]) -> list[GapAssessment]:
    if not plan_ids:
        return []
    return list(db.scalars(
        select(GapAssessment).where(GapAssessment.plan_id.in_(plan_ids))
    ))


def find_latest_assessment(db: Session, *, plan_id: UUID) -> GapAssessment | None:
    return db.scalar(
        select(GapAssessment).where(GapAssessment.plan_id == plan_id)
        .order_by(GapAssessment.iteration.desc()).limit(1)
    )


def find_by_fingerprint(
    db: Session, *, plan_id: UUID, search_iteration: int, fingerprint: str,
) -> GapAssessment | None:
    return db.scalar(select(GapAssessment).where(
        GapAssessment.plan_id == plan_id,
        GapAssessment.search_iteration == search_iteration,
        GapAssessment.input_fingerprint == fingerprint,
    ))

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import ScreeningDecision


def insert_decision(
    db: Session, *, candidate_id: UUID, decision: str, criterion_ids: list[str],
    reason: str, actor_id: UUID, source: str = "manual",
    prompt_version: str | None = None, model: str | None = None,
) -> ScreeningDecision:
    # The service holds the run lock while assigning the next version.
    latest = db.scalar(
        select(func.max(ScreeningDecision.version)).where(ScreeningDecision.candidate_id == candidate_id)
    )
    row = ScreeningDecision(
        candidate_id=candidate_id, version=(latest or 0) + 1, decision=decision,
        criterion_ids=criterion_ids, reason=reason, actor_id=actor_id,
        source=source, prompt_version=prompt_version, model=model,
    )
    db.add(row)
    db.flush()
    return row


def list_decisions(db: Session, *, candidate_id: UUID) -> list[ScreeningDecision]:
    return list(db.scalars(
        select(ScreeningDecision)
        .where(ScreeningDecision.candidate_id == candidate_id)
        .order_by(ScreeningDecision.version)
    ))


def get_latest_decision(db: Session, *, candidate_id: UUID) -> ScreeningDecision | None:
    return db.scalar(
        select(ScreeningDecision).where(ScreeningDecision.candidate_id == candidate_id)
        .order_by(ScreeningDecision.version.desc()).limit(1)
    )

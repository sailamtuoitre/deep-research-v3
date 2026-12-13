from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.module_search.models import RunCandidate

from .models import ScreeningDecision


def latest_decision_version(db: Session, candidate_id: UUID) -> int:
    return db.scalar(
        select(func.max(ScreeningDecision.version)).where(ScreeningDecision.candidate_id == candidate_id)
    ) or 0


def insert_decision(
    db: Session, *, candidate_id: UUID, decision: str, criterion_ids: list[str],
    reason: str, actor_id: UUID, source: str = "manual",
    prompt_version: str | None = None, model: str | None = None, version: int | None = None,
) -> ScreeningDecision:
    # The service holds the run lock while assigning the next version.
    if version is None:
        version = latest_decision_version(db, candidate_id) + 1
    row = ScreeningDecision(
        candidate_id=candidate_id, version=version, decision=decision,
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


def _undecided_candidates(plan_id: UUID):
    decision = select(ScreeningDecision.id).where(ScreeningDecision.candidate_id == RunCandidate.id)
    return select(RunCandidate.id).where(RunCandidate.plan_id == plan_id, ~decision.exists())


def list_undecided(db: Session, *, plan_id: UUID) -> list[UUID]:
    return list(db.scalars(_undecided_candidates(plan_id).order_by(RunCandidate.first_seen_at, RunCandidate.id)))


def count_undecided(db: Session, *, plan_id: UUID) -> int:
    return db.scalar(select(func.count()).select_from(_undecided_candidates(plan_id).subquery())) or 0


def list_latest_decisions(db: Session, candidate_ids: list[UUID]) -> list[ScreeningDecision]:
    ranked = select(
        ScreeningDecision,
        func.row_number().over(
            partition_by=ScreeningDecision.candidate_id,
            order_by=ScreeningDecision.version.desc(),
        ).label("decision_rank"),
    ).where(ScreeningDecision.candidate_id.in_(candidate_ids)).subquery()
    latest = aliased(ScreeningDecision, ranked)
    return list(db.scalars(
        select(latest).where(ranked.c.decision_rank == 1).order_by(latest.candidate_id)
    ))

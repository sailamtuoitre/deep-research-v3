from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domain import INITIAL_PLAN_VERSION, Plan, PlanCriterion, PlanQuery, PlanSubquestion
from .models import ResearchPlan


def _to_plan(row: ResearchPlan) -> Plan:
    return Plan(
        id=row.id,
        run_id=row.run_id,
        version=row.version,
        subquestions=row.subquestions,
        criteria=row.criteria,
        queries=row.queries,
        sources=row.sources,
        created_at=row.created_at,
    )


def insert_initial_plan(
    db: Session,
    *,
    run_id: UUID,
    subquestions: list[PlanSubquestion],
    criteria: list[PlanCriterion],
    queries: list[PlanQuery],
    sources: list[str],
) -> Plan:
    row = ResearchPlan(
        run_id=run_id,
        version=INITIAL_PLAN_VERSION,
        subquestions=subquestions,
        criteria=criteria,
        queries=queries,
        sources=sources,
    )
    db.add(row)
    db.flush()
    return _to_plan(row)


def find_initial_plan(db: Session, *, run_id: UUID) -> Plan | None:
    stmt = select(ResearchPlan).where(
        ResearchPlan.run_id == run_id,
        ResearchPlan.version == INITIAL_PLAN_VERSION,
    )
    row = db.scalars(stmt).one_or_none()
    return _to_plan(row) if row is not None else None


def find_plan(db: Session, *, plan_id: UUID) -> Plan | None:
    row = db.get(ResearchPlan, plan_id)
    return _to_plan(row) if row is not None else None


def find_current_plan(db: Session, *, run_id: UUID) -> Plan | None:
    stmt = (
        select(ResearchPlan)
        .where(ResearchPlan.run_id == run_id)
        .order_by(ResearchPlan.version.desc())
        .limit(1)
    )
    row = db.scalar(stmt)
    return _to_plan(row) if row is not None else None


def list_plans(db: Session, *, run_id: UUID) -> list[Plan]:
    stmt = (
        select(ResearchPlan)
        .where(ResearchPlan.run_id == run_id)
        .order_by(ResearchPlan.version)
    )
    return [_to_plan(row) for row in db.scalars(stmt)]

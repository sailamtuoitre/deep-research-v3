from sqlalchemy.orm import Session

from app.module_planning.service import read_current_plan
from app.module_planning.schemas import PlanResponse
from app.module_runs.domain import Run

from . import repository
from .domain import ApprovalConflict, content_hash
from .models import ApprovalRequest


def current_plan(db: Session, run: Run) -> PlanResponse | None:
    return read_current_plan(db, run_id=run.id)


def matches_plan(request: ApprovalRequest, plan: PlanResponse | None) -> bool:
    snapshot = request.snapshot
    return (
        plan is not None
        and snapshot.plan_id == plan.id
        and snapshot.plan_version == plan.version
        and snapshot.content_hash == content_hash(plan.model_dump(mode="json"))
        and snapshot.content_hash == content_hash(snapshot.payload)
    )


def get_approved_plan(db: Session, *, run: Run) -> PlanResponse:
    plan = current_plan(db, run)
    if plan is not None:
        snapshot = repository.find_approved_snapshot(db, run_id=run.id, plan_id=plan.id)
        if (
            snapshot is not None
            and snapshot.plan_version == plan.version
            and snapshot.content_hash == content_hash(snapshot.payload)
            and snapshot.content_hash == content_hash(plan.model_dump(mode="json"))
        ):
            return PlanResponse.model_validate(snapshot.payload)
    raise ApprovalConflict("The current plan must be approved at A1.")

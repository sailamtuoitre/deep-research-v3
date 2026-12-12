from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.service import get_approved_plan
from app.module_planning import service as planning
from app.module_Reading import service as reading
from app.module_runs import service as runs
from app.module_runs.domain import RunStatus

from . import repository
from .domain import GapCheckConflict
from .models import GapAssessment
from .schemas import AssessmentCreate, AssessmentResponse


def record_assessment(
    db: Session, *, caller_id: UUID, run_id: UUID, request: AssessmentCreate,
) -> AssessmentResponse:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        if run.status != RunStatus.SEARCHING:
            raise GapCheckConflict("Gap Check requires a run that has started Search.")
        plan = get_approved_plan(db, run=run)
        if request.plan_id != plan.id:
            raise GapCheckConflict("Assessment must use the current approved plan.")

        if request.evidence_ids:
            allowed_ids = {
                item.id
                for item in reading.list_evidence(db, caller_id=caller_id, run_id=run_id)
                if item.plan_id == plan.id and item.plan_version == plan.version
            }
            if not allowed_ids.issuperset(request.evidence_ids):
                raise GapCheckConflict("Evidence IDs must belong to the current approved plan.")

        data = request.model_dump(mode="json", exclude={"plan_id"})
        data["evidence_ids"] = list(dict.fromkeys(data["evidence_ids"]))
        row = repository.insert_assessment(
            db, GapAssessment(plan_id=plan.id, actor_id=caller_id, **data),
        )
        return AssessmentResponse.model_validate(row)


def list_assessments(db: Session, *, caller_id: UUID, run_id: UUID) -> list[AssessmentResponse]:
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    versions = {plan.id: plan.version for plan in plans}
    rows = repository.list_assessments(db, plan_ids=list(versions))
    rows.sort(key=lambda row: (versions[row.plan_id], row.iteration))
    return [AssessmentResponse.model_validate(row) for row in rows]

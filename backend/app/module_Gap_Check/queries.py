from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from . import repository
from .schemas import AssessmentResponse


@dataclass(frozen=True)
class AssessmentView:
    assessment: AssessmentResponse
    search_iteration: int | None
    input_fingerprint: str | None
    workflow_context: dict | None


def read_latest_assessment(db: Session, *, plan_id: UUID) -> AssessmentView | None:
    # The caller authorizes the run and plan in its transaction.
    row = repository.find_latest_assessment(db, plan_id=plan_id)
    if row is None:
        return None
    return AssessmentView(
        AssessmentResponse.model_validate(row), row.search_iteration,
        row.input_fingerprint, row.workflow_context,
    )

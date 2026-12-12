from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_Approval.domain import ApprovalConflict
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import service
from .domain import GapCheckConflict
from .schemas import AssessmentCreate, AssessmentResponse

router = APIRouter(prefix="/api/v1/runs/{run_id}/gap-check", tags=["gap-check"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


@router.post("/assessments", response_model=AssessmentResponse, status_code=status.HTTP_201_CREATED)
def record_assessment(run_id: UUID, request: AssessmentCreate, caller_id: Caller, db: Database):
    try:
        return service.record_assessment(db, caller_id=caller_id, run_id=run_id, request=request)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except (ApprovalConflict, GapCheckConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/assessments", response_model=list[AssessmentResponse])
def list_assessments(run_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.list_assessments(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error

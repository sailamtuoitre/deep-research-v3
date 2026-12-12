from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_Approval.domain import ApprovalConflict
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import service
from .domain import ReportConflict
from .schemas import ReportCreate, ReportResponse


router = APIRouter(prefix="/api/v1/runs/{run_id}/report", tags=["report"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


@router.post(
    "", response_model=ReportResponse, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": ReportResponse}},
)
def create_report(run_id: UUID, request: ReportCreate, response: Response, caller_id: Caller, db: Database):
    try:
        report, created = service.create_report(db, caller_id=caller_id, run_id=run_id, request=request)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except (ApprovalConflict, ReportConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return report


@router.get("", response_model=ReportResponse)
def get_report(
    run_id: UUID, caller_id: Caller, db: Database,
    version: Annotated[int | None, Query(ge=1)] = None,
):
    try:
        report = service.get_report(db, caller_id=caller_id, run_id=run_id, version=version)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    return report

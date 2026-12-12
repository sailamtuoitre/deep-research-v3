from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_Approval.domain import ApprovalConflict
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import service
from .domain import SynthesisConflict
from .schemas import FindingsCreate, FindingsResponse

router = APIRouter(prefix="/api/v1/runs/{run_id}/synthesis", tags=["synthesis"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


@router.post(
    "/findings", response_model=FindingsResponse, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": FindingsResponse}},
)
def create_findings(run_id: UUID, request: FindingsCreate, response: Response, caller_id: Caller, db: Database):
    try:
        findings, created = service.create_findings(db, caller_id=caller_id, run_id=run_id, request=request)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except (ApprovalConflict, SynthesisConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return findings


@router.get("/findings", response_model=list[FindingsResponse])
def list_findings(run_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.list_findings(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error

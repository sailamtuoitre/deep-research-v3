from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import evidence, service
from .domain import ApprovalConflict
from .schemas import ApprovalDecisionResponse, ApprovalResponse, SubmitDecisionRequest

router = APIRouter(prefix="/api/v1", tags=["approval"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


@router.post(
    "/runs/{run_id}/approvals", response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED, responses={200: {"model": ApprovalResponse}},
)
def create_request(run_id: UUID, response: Response, caller_id: Caller, db: Database):
    try:
        approval, created = service.create_request(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except ApprovalConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return approval


@router.get("/runs/{run_id}/approvals", response_model=list[ApprovalResponse])
def list_requests(run_id: UUID, caller_id: Caller, db: Database, gate: Literal["A1", "A2"] = "A1"):
    try:
        return service.list_requests(db, caller_id=caller_id, run_id=run_id, gate=gate)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalDecisionResponse)
def submit_decision(approval_id: UUID, body: SubmitDecisionRequest, caller_id: Caller, db: Database):
    try:
        return service.submit_decision(db, caller_id=caller_id, approval_id=approval_id, body=body)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Approval request not found.") from error
    except ApprovalConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/runs/{run_id}/approvals/a2", response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED, responses={200: {"model": ApprovalResponse}},
)
def create_evidence_request(run_id: UUID, response: Response, caller_id: Caller, db: Database):
    try:
        approval, created = evidence.create_request(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except ApprovalConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return approval

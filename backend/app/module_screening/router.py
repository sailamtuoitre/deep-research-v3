from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_Approval.domain import ApprovalConflict
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import service
from .domain import CandidateNotFound, ScreeningConflict
from .schemas import CriteriaResponse, DecisionCreate, DecisionResponse

router = APIRouter(prefix="/api/v1/runs/{run_id}/screening", tags=["screening"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


@router.get("/criteria", response_model=CriteriaResponse)
def get_criteria(run_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.get_criteria(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except (ApprovalConflict, ScreeningConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/candidates/{candidate_id}/decisions", response_model=DecisionResponse,
             status_code=status.HTTP_201_CREATED)
def record_decision(run_id: UUID, candidate_id: UUID, request: DecisionCreate, caller_id: Caller, db: Database):
    try:
        return service.record_decision(
            db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id, request=request,
        )
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except CandidateNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ApprovalConflict, ScreeningConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/candidates/{candidate_id}/decisions", response_model=list[DecisionResponse])
def list_decisions(run_id: UUID, candidate_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.list_decisions(db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except CandidateNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

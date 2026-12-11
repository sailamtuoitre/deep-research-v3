from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_Approval.domain import ApprovalConflict
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import service
from .adapters.arxiv import ArxivSource
from .adapters.europe_pmc import EuropePmcSource
from .domain import SearchConflict
from .ports import SearchSourcePort
from .schemas import AttemptResponse, CandidateResponse

router = APIRouter(prefix="/api/v1/runs/{run_id}/search", tags=["search"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


def get_search_sources() -> dict[str, SearchSourcePort]:
    return {"europe_pmc": EuropePmcSource(), "arxiv": ArxivSource()}


Sources = Annotated[dict[str, SearchSourcePort], Depends(get_search_sources)]


@router.post("", response_model=list[AttemptResponse], status_code=status.HTTP_201_CREATED)
def execute_search(run_id: UUID, caller_id: Caller, db: Database, sources: Sources):
    try:
        return service.execute_search(db, caller_id=caller_id, run_id=run_id, sources=sources)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error
    except (ApprovalConflict, SearchConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/attempts", response_model=list[AttemptResponse])
def list_attempts(run_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.list_attempts(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error


@router.get("/candidates", response_model=list[CandidateResponse])
def list_candidates(run_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.list_candidates(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=404, detail="Run not found.") from error

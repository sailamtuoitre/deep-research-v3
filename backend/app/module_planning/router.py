from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_runs.domain import RunRuleViolation
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound

from . import service
from .schemas import PlanResponse

router = APIRouter(prefix="/api/v1/runs/{run_id}/plans", tags=["planning"])


@router.post(
    "",
    response_model=PlanResponse,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": PlanResponse, "description": "Plan v1 đã tồn tại."}},
)
def create_initial_plan(
    run_id: UUID,
    response: Response,
    caller_id: Annotated[UUID, Depends(get_caller_id)],
    db: Annotated[Session, Depends(get_db)],
) -> PlanResponse:
    try:
        plan, created = service.create_initial_plan(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except RunRuleViolation as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return PlanResponse.model_validate(plan)


@router.get("", response_model=list[PlanResponse])
def list_plans(
    run_id: UUID,
    caller_id: Annotated[UUID, Depends(get_caller_id)],
    db: Annotated[Session, Depends(get_db)],
) -> list[PlanResponse]:
    try:
        plans = service.list_plans(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return [PlanResponse.model_validate(plan) for plan in plans]

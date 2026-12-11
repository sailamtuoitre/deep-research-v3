from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db

from . import service
from .domain import RunRuleViolation
from .schemas import CreateRunRequest, RunResponse

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


def get_caller_id(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> UUID:
    """Lấy UUID từ request hoặc dùng chủ sở hữu cố định khi chạy local."""
    caller_id = getattr(request.state, "caller_id", None)
    if isinstance(caller_id, UUID):
        return caller_id
    if settings.local_owner_id is not None:
        return settings.local_owner_id
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Yêu cầu xác thực.",
    )


@router.post("", response_model=RunResponse, status_code=status.HTTP_201_CREATED)
def create_run(
    body: CreateRunRequest,
    caller_id: Annotated[UUID, Depends(get_caller_id)],
    db: Annotated[Session, Depends(get_db)],
) -> RunResponse:
    try:
        run_id = service.create_run(db, caller_id=caller_id, question=body.question)
    except RunRuleViolation as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error

    run = service.get_run(db, caller_id=caller_id, run_id=run_id)
    return RunResponse.model_validate(run)


@router.get("/{run_id}", response_model=RunResponse)
def get_run(
    run_id: UUID,
    caller_id: Annotated[UUID, Depends(get_caller_id)],
    db: Annotated[Session, Depends(get_db)],
) -> RunResponse:
    try:
        run = service.get_run(db, caller_id=caller_id, run_id=run_id)
    except service.RunNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy lượt nghiên cứu."
        ) from error
    return RunResponse.model_validate(run)

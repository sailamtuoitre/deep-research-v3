from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.module_Approval.domain import ApprovalConflict
from app.module_runs.router import get_caller_id
from app.module_runs.service import RunNotFound
from app.module_screening.domain import CandidateNotFound
from app.shared.llm import LLMError, LLMTimeoutError, ProposalRejected

from . import service
from .agent import ReadingAgent
from .adapters.sources import ReadingSources
from .domain import FullTextError, ReadingConflict
from .ports import FullTextProvider
from .schemas import AgentEvidenceResponse, EvidenceCreate, EvidenceResponse, FullTextResponse

router = APIRouter(prefix="/runs/{run_id}", tags=["reading"])
Caller = Annotated[UUID, Depends(get_caller_id)]
Database = Annotated[Session, Depends(get_db)]


def get_full_text_provider() -> FullTextProvider:
    return ReadingSources()


Provider = Annotated[FullTextProvider, Depends(get_full_text_provider)]


def _reading_error(error: Exception) -> HTTPException:
    if isinstance(error, FullTextError):
        return HTTPException(status_code=error.status_code, detail=error.code)
    if isinstance(error, RunNotFound):
        return HTTPException(status_code=404, detail="Run not found.")
    if isinstance(error, CandidateNotFound):
        return HTTPException(status_code=404, detail=str(error))
    return HTTPException(status_code=409, detail=str(error))

@router.get("/reading/candidates/{candidate_id}/full-text", response_model=FullTextResponse)
def get_full_text(run_id: UUID, candidate_id: UUID, caller_id: Caller, db: Database, provider: Provider):
    try:
        return service.get_full_text(
            db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id, provider=provider,
        )
    except (RunNotFound, CandidateNotFound, ApprovalConflict, ReadingConflict, FullTextError) as error:
        raise _reading_error(error) from error


@router.post("/reading/candidates/{candidate_id}/evidence", response_model=EvidenceResponse,
             status_code=status.HTTP_201_CREATED)
def record_evidence(
    run_id: UUID, candidate_id: UUID, request: EvidenceCreate, caller_id: Caller, db: Database, provider: Provider,
):
    try:
        return service.record_evidence(
            db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id, provider=provider, request=request,
        )
    except (RunNotFound, CandidateNotFound, ApprovalConflict, ReadingConflict, FullTextError) as error:
        raise _reading_error(error) from error


@router.post(
    "/reading/candidates/{candidate_id}/evidence/agent",
    response_model=AgentEvidenceResponse,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": AgentEvidenceResponse, "description": "No matching evidence."}},
)
async def record_agent_evidence(
    run_id: UUID, candidate_id: UUID, request: Request, response: Response,
    caller_id: Caller, db: Database, provider: Provider,
) -> AgentEvidenceResponse:
    llm = getattr(request.app.state, "reading_llm", None)
    if llm is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="reading_llm_unavailable")
    try:
        result = await service.record_agent_evidence(
            db, caller_id=caller_id, run_id=run_id, candidate_id=candidate_id,
            provider=provider, agent=ReadingAgent(llm),
        )
    except (RunNotFound, CandidateNotFound, ApprovalConflict, ReadingConflict, FullTextError) as error:
        raise _reading_error(error) from error
    except LLMTimeoutError as error:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=error.code) from error
    except LLMError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=error.code) from error
    except ProposalRejected as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="reading_proposal_rejected") from error
    if not result.evidences:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/evidence", response_model=list[EvidenceResponse])
def list_evidence(run_id: UUID, caller_id: Caller, db: Database):
    try:
        return service.list_evidence(db, caller_id=caller_id, run_id=run_id)
    except RunNotFound as error:
        raise _reading_error(error) from error

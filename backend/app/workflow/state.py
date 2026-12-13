
from enum import StrEnum
from typing import NotRequired, TypedDict
from uuid import UUID

from app.module_Approval.domain import GateOutcome


class RunStage(StrEnum):
    PLANNING = "planning"
    SEARCH = "search"
    SCREENING = "screening"
    READING = "reading"
    GAP_CHECK = "gap_check"
    SYNTHESIS = "synthesis"
    REPORT = "report"


class WorkflowState(TypedDict):
    run_id: UUID
    iteration: int
    entry: str  # Node bắt đầu do load_state() tính, không lưu DB.
    plan_id: NotRequired[UUID]
    plan_version: NotRequired[int]
    stage: NotRequired[RunStage]
    evidence_snapshot_id: NotRequired[UUID]
    approval_id: NotRequired[UUID | None]
    snapshot_id: NotRequired[UUID | None]
    approval_outcome: NotRequired[GateOutcome]
    screening_status: NotRequired[str]
    search_status: NotRequired[str]
    stop_reason: NotRequired[str]


from enum import StrEnum
from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict
from uuid import UUID

from app.module_Approval.domain import GateOutcome
from app.module_Gap_Check.domain import GapAssessmentRef, NextAction


class RunStage(StrEnum):
    PLANNING = "planning"
    SEARCH = "search"
    SCREENING = "screening"
    READING = "reading"
    GAP_CHECK = "gap_check"
    SYNTHESIS = "synthesis"
    REPORT = "report"


ReadingStatus = Literal["completed", "empty", "blocked", "failed"]


@dataclass(frozen=True)
class ReadingOutcome:
    status: ReadingStatus
    result_ids: tuple[UUID, ...] = ()
    evidence_ids: tuple[UUID, ...] = ()
    missing_candidate_ids: tuple[UUID, ...] = ()
    error_code: str | None = None
    error_candidate_id: UUID | None = None


@dataclass(frozen=True)
class GapOutcome:
    status: Literal["completed", "blocked", "failed"]
    assessment: GapAssessmentRef | None = None
    error_code: str | None = None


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
    reading_status: NotRequired[ReadingStatus]
    reading_result_ids: NotRequired[list[UUID]]
    evidence_ids: NotRequired[list[UUID]]
    reading_missing_candidate_ids: NotRequired[list[UUID]]
    reading_error_code: NotRequired[str | None]
    reading_error_candidate_id: NotRequired[UUID | None]
    gap_status: NotRequired[Literal["completed", "blocked", "failed"]]
    gap_assessment_id: NotRequired[UUID | None]
    gap_assessment_iteration: NotRequired[int | None]
    gap_next_action: NotRequired[NextAction | None]
    gap_error_code: NotRequired[str | None]

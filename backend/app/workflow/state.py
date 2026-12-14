
from enum import StrEnum
from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict
from uuid import UUID

from app.module_Approval.domain import GateOutcome
from app.module_report.schemas import ReportStatus
from app.module_Gap_Check.domain import GapAssessmentRef, NextAction


class RunStage(StrEnum):
    PLANNING = "planning"
    SEARCH = "search"
    SCREENING = "screening"
    READING = "reading"
    GAP_CHECK = "gap_check"
    A2 = "a2_gate"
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


@dataclass(frozen=True)
class A2Outcome:
    outcome: GateOutcome
    approval_id: UUID | None = None
    snapshot_id: UUID | None = None
    reason: str | None = None
    error_code: str | None = None
    failed: bool = False


@dataclass(frozen=True)
class FindingsOutcome:
    finding_id: UUID | None = None
    error_code: str | None = None
    failed: bool = False


@dataclass(frozen=True)
class ReportOutcome:
    report_id: UUID | None = None
    version: int | None = None
    status: ReportStatus | None = None
    error_code: str | None = None
    failed: bool = False


class WorkflowState(TypedDict):
    run_id: UUID
    iteration: int
    entry: str  # Node bắt đầu do load_state() tính, không lưu DB.
    plan_id: NotRequired[UUID]
    plan_version: NotRequired[int]
    stage: NotRequired[RunStage]
    evidence_snapshot_id: NotRequired[UUID | None]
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
    gap_reason: NotRequired[str | None]
    a2_outcome: NotRequired[GateOutcome]
    a2_approval_id: NotRequired[UUID | None]
    a2_decision_reason: NotRequired[str | None]
    a2_error_code: NotRequired[str | None]
    finding_id: NotRequired[UUID | None]
    synthesis_error_code: NotRequired[str | None]
    report_id: NotRequired[UUID | None]
    report_version: NotRequired[int | None]
    report_status: NotRequired[ReportStatus | None]
    report_error_code: NotRequired[str | None]
    workflow_outcome: NotRequired[Literal["waiting_a2", "completed", "blocked", "failed"]]

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID


class RunStatus(str, Enum):
    CREATED = "created"
    PENDING_A1 = "pending_a1"
    READY_FOR_SEARCH = "ready_for_search"
    PLAN_REVISION_REQUESTED = "plan_revision_requested"
    CANCELLED = "cancelled"
    SEARCHING = "searching"


@dataclass(frozen=True)
class Run:
    id: UUID
    owner_id: UUID
    question: str
    status: RunStatus
    stage: str | None
    state_version: int
    created_at: datetime
    updated_at: datetime


class RunRuleViolation(ValueError):
    """Vi phạm quy tắc nghiệp vụ của research run."""


def plan_ready_for_a1(status: RunStatus) -> RunStatus:
    if status != RunStatus.CREATED:
        raise RunRuleViolation("Run phải ở trạng thái created để tạo plan đầu tiên.")
    return RunStatus.PENDING_A1


def approve_a1(
    status: RunStatus,
    *,
    current_plan_version: int,
    requested_plan_version: int,
) -> RunStatus:
    if status != RunStatus.PENDING_A1:
        raise RunRuleViolation("Run phải đang chờ duyệt A1.")

    if requested_plan_version != current_plan_version:
        raise RunRuleViolation("Chỉ được duyệt phiên bản plan hiện hành.")

    return RunStatus.READY_FOR_SEARCH

def validate_research_question(value: str) -> str:
    question = value.strip()
    if not question:
        raise RunRuleViolation("Câu hỏi nghiên cứu không được để trống.")
    return question
    
def start_search(status: RunStatus) -> RunStatus:
    if status != RunStatus.READY_FOR_SEARCH:
        raise RunRuleViolation("Run phải được duyệt A1 trước khi bắt đầu Search.")

    return RunStatus.SEARCHING

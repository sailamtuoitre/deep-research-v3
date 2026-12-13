from typing import Literal

from app.module_Approval.domain import GateOutcome

from .state import WorkflowState


def route_entry(state: WorkflowState) -> str:
    entry = state["entry"]
    return entry if entry in ("planning", "a1_gate", "search", "screening", "reading", "stop") else "stop"


def after_a1(state: WorkflowState) -> Literal["search", "wait", "stop"]:
    if state.get("approval_outcome") == GateOutcome.APPROVED:
        return "search"
    if state.get("approval_outcome") == GateOutcome.PENDING:
        return "wait"
    return "stop"


def after_search(state: WorkflowState) -> Literal["screening", "stop"]:
    if state.get("search_status") in ("completed", "partial"):
        return "screening"
    return "stop"


def after_screening(state: WorkflowState) -> Literal["reading", "stop"]:
    return "reading" if state.get("screening_status") == "completed" else "stop"

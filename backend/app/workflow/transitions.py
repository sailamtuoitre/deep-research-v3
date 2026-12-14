from typing import Literal

from app.module_Approval.domain import GateOutcome

from app.module_Gap_Check.domain import NextAction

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


def after_reading(state: WorkflowState) -> Literal["gap_check", "stop"]:
    return "gap_check" if state.get("reading_status") in ("completed", "empty") else "stop"


def after_gap_check(state: WorkflowState) -> Literal["a2_gate", "report_draft", "stop"]:
    if state.get("gap_status") != "completed":
        return "stop"
    if state.get("gap_next_action") == NextAction.PROCEED:
        return "a2_gate"
    if state.get("gap_next_action") == NextAction.CREATE_DRAFT:
        return "report_draft"
    return "stop"


def after_a2(state: WorkflowState) -> Literal["synthesis", "wait", "stop"]:
    if state.get("a2_outcome") == GateOutcome.APPROVED:
        return "synthesis"
    if state.get("a2_outcome") == GateOutcome.PENDING:
        return "wait"
    return "stop"


def after_synthesis(state: WorkflowState) -> Literal["report_reviewed", "stop"]:
    return "report_reviewed" if state.get("finding_id") is not None else "stop"


def after_report(state: WorkflowState) -> Literal["done", "stop"]:
    return "done" if state.get("workflow_outcome") == "completed" else "stop"

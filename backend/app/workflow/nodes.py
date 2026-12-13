from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.module_Approval.domain import GateOutcome

from .state import GapOutcome, ReadingOutcome, RunStage, WorkflowState


@dataclass(frozen=True)
class PlanRef:
    id: UUID
    version: int


@dataclass(frozen=True)
class GateInfo:
    outcome: GateOutcome
    approval_id: UUID | None
    snapshot_id: UUID | None


class Steps(Protocol):
    async def load_state(self, run_id: UUID, *, actor_id: UUID) -> WorkflowState: ...
    async def plan(self, run_id: UUID, *, actor_id: UUID) -> PlanRef: ...
    async def ensure_a1(self, run_id: UUID, plan_id: UUID, *, actor_id: UUID) -> GateInfo: ...


    async def search(
        self, run_id: UUID, plan: PlanRef, iteration: int, *, actor_id: UUID,
    ) -> str: ...

    async def screen_all(
        self, run_id: UUID, plan: PlanRef, *, actor_id: UUID,
    ) -> str: ...


    async def read_all(
        self, run_id: UUID, plan: PlanRef, iteration: int, *, actor_id: UUID,
    ) -> ReadingOutcome: ...


    async def assess_gaps(
        self, run_id: UUID, plan: PlanRef, iteration: int, *,
        actor_id: UUID, reading_result_ids: tuple[UUID, ...],
    ) -> GapOutcome: ...


def build_nodes(steps: Steps, *, actor_id: UUID) -> dict:
    async def planning(state: WorkflowState) -> dict:
        plan = await steps.plan(state["run_id"], actor_id=actor_id)
        return {
            "stage": RunStage.PLANNING,
            "plan_id": plan.id,
            "plan_version": plan.version,
            "entry": "a1_gate",
        }

    async def a1_gate(state: WorkflowState) -> dict:
        gate = await steps.ensure_a1(state["run_id"], state["plan_id"], actor_id=actor_id)
        return {
            "approval_outcome": gate.outcome,
            "approval_id": gate.approval_id,
            "snapshot_id": gate.snapshot_id,
        }

    async def search(state: WorkflowState) -> dict:
        plan = PlanRef(state["plan_id"], state["plan_version"])
        iteration = state["iteration"]
        status = await steps.search(state["run_id"], plan, iteration, actor_id=actor_id)
        return {"stage": RunStage.SEARCH, "iteration": iteration, "search_status": status}

    async def screening(state: WorkflowState) -> dict:
        plan = PlanRef(state["plan_id"], state["plan_version"])
        status = await steps.screen_all(state["run_id"], plan, actor_id=actor_id)
        return {"stage": RunStage.SCREENING, "screening_status": status}

    async def reading(state: WorkflowState) -> dict:
        plan = PlanRef(state["plan_id"], state["plan_version"])
        result = await steps.read_all(state["run_id"], plan, state["iteration"], actor_id=actor_id)
        return {
            "stage": RunStage.READING,
            "reading_status": result.status,
            "reading_result_ids": list(result.result_ids),
            "evidence_ids": list(result.evidence_ids),
            "reading_missing_candidate_ids": list(result.missing_candidate_ids),
            "reading_error_code": result.error_code,
            "reading_error_candidate_id": result.error_candidate_id,
        }

    async def gap_check(state: WorkflowState) -> dict:
        result = await steps.assess_gaps(
            state["run_id"], PlanRef(state["plan_id"], state["plan_version"]),
            state["iteration"], actor_id=actor_id, reading_result_ids=tuple(state["reading_result_ids"]),
        )
        assessment = result.assessment
        return {
            "stage": RunStage.GAP_CHECK,
            "gap_status": result.status,
            "gap_assessment_id": assessment.assessment_id if assessment else None,
            "gap_assessment_iteration": assessment.assessment_iteration if assessment else None,
            "gap_next_action": assessment.next_action if assessment else None,
            "gap_error_code": result.error_code,
        }

    async def stop(state: WorkflowState) -> dict:
        search_status = state.get("search_status")
        gate = state.get("approval_outcome")
        if state.get("gap_status") in ("blocked", "failed"):
            reason = state["gap_error_code"]
        elif state.get("reading_status") in ("blocked", "failed"):
            reason = f"reading_{state['reading_status']}"
        elif search_status in ("failed", "blocked", "busy", "over_budget"):
            reason = f"search_{search_status}"
        elif state.get("screening_status") in ("failed", "blocked", "busy", "over_budget"):
            reason = f"screening_{state['screening_status']}"
        elif gate is not None and gate not in (GateOutcome.APPROVED, GateOutcome.PENDING):
            reason = f"gate_{gate}"
        else:
            reason = "unsupported_transition"
        return {"entry": "stop", "stop_reason": reason}

    return {"planning": planning, "a1_gate": a1_gate, "search": search, "screening": screening, "reading": reading, "gap_check": gap_check, "stop": stop}

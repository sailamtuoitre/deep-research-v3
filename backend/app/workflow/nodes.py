from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.module_Approval.domain import GateOutcome

from app.module_report.schemas import ReportStatus

from .state import A2Outcome, FindingsOutcome, GapOutcome, ReadingOutcome, ReportOutcome, RunStage, WorkflowState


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


    async def ensure_a2(
        self, run_id: UUID, plan: PlanRef, *, actor_id: UUID, expected_assessment_id: UUID,
    ) -> A2Outcome: ...

    async def synthesize(
        self, run_id: UUID, *, actor_id: UUID, expected_snapshot_id: UUID,
    ) -> FindingsOutcome: ...

    async def write_report(
        self, run_id: UUID, *, actor_id: UUID, expected_assessment_id: UUID,
        expected_snapshot_id: UUID | None, finding_id: UUID | None, status: ReportStatus,
    ) -> ReportOutcome: ...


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
            "gap_reason": assessment.reason if assessment else None,
        }

    async def a2_gate(state: WorkflowState) -> dict:
        result = await steps.ensure_a2(
            state["run_id"], PlanRef(state["plan_id"], state["plan_version"]),
            actor_id=actor_id, expected_assessment_id=state["gap_assessment_id"],
        )
        update = {
            "stage": RunStage.A2,
            "a2_outcome": result.outcome,
            "a2_approval_id": result.approval_id,
            "evidence_snapshot_id": result.snapshot_id,
            "a2_decision_reason": result.reason,
        }
        if result.outcome == GateOutcome.PENDING:
            update["workflow_outcome"] = "waiting_a2"
        elif result.outcome != GateOutcome.APPROVED:
            update["workflow_outcome"] = "failed" if result.failed else "blocked"
            update["a2_error_code"] = result.error_code or f"a2_{result.outcome}"
        return update

    async def synthesis(state: WorkflowState) -> dict:
        result = await steps.synthesize(
            state["run_id"], actor_id=actor_id, expected_snapshot_id=state["evidence_snapshot_id"],
        )
        update = {"stage": RunStage.SYNTHESIS, "finding_id": result.finding_id}
        if result.finding_id is None:
            update["workflow_outcome"] = "failed" if result.failed else "blocked"
            update["synthesis_error_code"] = result.error_code or "synthesis_missing_finding"
        return update

    async def write_report(state: WorkflowState, status: ReportStatus) -> dict:
        result = await steps.write_report(
            state["run_id"], actor_id=actor_id, expected_assessment_id=state["gap_assessment_id"],
            expected_snapshot_id=state.get("evidence_snapshot_id"),
            finding_id=state.get("finding_id"), status=status,
        )
        if result.report_id is None or result.version is None or result.status != status:
            return {
                "stage": RunStage.REPORT,
                "workflow_outcome": "failed" if result.failed else "blocked",
                "report_error_code": result.error_code or "report_missing_artifact",
            }
        return {
            "stage": RunStage.REPORT, "workflow_outcome": "completed",
            "report_id": result.report_id, "report_version": result.version, "report_status": result.status,
        }

    async def report_reviewed(state: WorkflowState) -> dict:
        return await write_report(state, "reviewed")

    async def report_draft(state: WorkflowState) -> dict:
        return await write_report(state, "draft")

    async def stop(state: WorkflowState) -> dict:
        search_status = state.get("search_status")
        gate = state.get("approval_outcome")
        downstream_error = state.get("report_error_code") or state.get("synthesis_error_code") or state.get("a2_error_code")
        if downstream_error:
            reason = downstream_error
        elif state.get("gap_status") == "completed" and state.get("gap_next_action"):
            reason = state["gap_reason"] or state["gap_next_action"].value
        elif state.get("gap_status") in ("blocked", "failed"):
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
        return {
            "entry": "stop", "stop_reason": reason,
            "workflow_outcome": state.get("workflow_outcome") or (
                "failed" if "failed" in (
                    state.get("gap_status"), state.get("reading_status"), search_status,
                    state.get("screening_status"),
                ) else "blocked"
            ),
        }

    return {
        "planning": planning, "a1_gate": a1_gate, "search": search, "screening": screening,
        "reading": reading, "gap_check": gap_check, "a2_gate": a2_gate, "synthesis": synthesis,
        "report_draft": report_draft, "report_reviewed": report_reviewed, "stop": stop,
    }

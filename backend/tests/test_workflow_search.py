import asyncio
from uuid import uuid4

import pytest

from app.module_Approval.domain import GateOutcome
from app.module_runs.domain import RunStatus
from app.module_search.domain import SearchStatus
from app.workflow.graph import run_workflow
from app.workflow.nodes import GateInfo, PlanRef
from app.workflow.state import RunStage
from app.workflow.steps import derive_entry


class FakeSteps:
    def __init__(self, *, gate=GateOutcome.APPROVED, status="completed", entry="planning"):
        self.plan_ref = PlanRef(uuid4(), 1)
        self.gate = gate
        self.status = status
        self.entry = entry
        self.calls = []

    async def load_state(self, run_id, *, actor_id):
        return {
            "run_id": run_id, "iteration": 1, "entry": self.entry,
            "plan_id": self.plan_ref.id, "plan_version": self.plan_ref.version,
        }

    async def plan(self, run_id, *, actor_id):
        self.calls.append("planning")
        return self.plan_ref

    async def ensure_a1(self, run_id, plan_id, *, actor_id):
        self.calls.append("a1")
        return GateInfo(self.gate, None, None)

    async def search(self, run_id, plan, iteration, *, actor_id):
        assert plan == self.plan_ref
        assert iteration == 1
        self.calls.append("search")
        return self.status


@pytest.mark.parametrize(("gate", "status", "calls", "reason"), [
    (GateOutcome.APPROVED, "completed", ["planning", "a1", "search"], None),
    (GateOutcome.PENDING, "completed", ["planning", "a1"], None),
    (GateOutcome.APPROVED, "partial", ["planning", "a1", "search"], None),
    (GateOutcome.APPROVED, "failed", ["planning", "a1", "search"], "search_failed"),
    (GateOutcome.APPROVED, "blocked", ["planning", "a1", "search"], "search_blocked"),
    (GateOutcome.APPROVED, "busy", ["planning", "a1", "search"], "search_busy"),
])
def test_workflow_routes_search_results(gate, status, calls, reason):
    steps = FakeSteps(gate=gate, status=status)
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))

    assert steps.calls == calls
    assert result.get("stop_reason") == reason
    if "search" in calls:
        assert result["stage"] == RunStage.SEARCH
        assert result["search_status"] == status
    else:
        assert "search_status" not in result


def test_workflow_resumes_directly_at_search():
    steps = FakeSteps(entry="search")
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    assert steps.calls == ["search"]
    assert result["search_status"] == "completed"


@pytest.mark.parametrize(("status", "entry"), [
    (SearchStatus.INCOMPLETE, "search"),
    (SearchStatus.COMPLETED, "screening"),
    (SearchStatus.PARTIAL, "screening"),
])
def test_search_resume_resolves_entry(status, entry):
    assert derive_entry(
        RunStatus.SEARCHING, has_plan=True, a1_outcome=GateOutcome.APPROVED, search_status=status,
    ) == entry

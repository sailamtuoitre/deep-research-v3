import asyncio
from uuid import uuid4

import pytest

from app.module_Approval.domain import GateOutcome
from app.module_Gap_Check.domain import GapAssessmentRef, NextAction
from app.module_runs.domain import RunStatus
from app.module_search.domain import SearchStatus
from app.workflow.graph import run_workflow
from app.workflow.nodes import GateInfo, PlanRef
from app.workflow.state import A2Outcome, FindingsOutcome, GapOutcome, ReadingOutcome, ReportOutcome, RunStage
from app.workflow.steps import derive_entry


class FakeSteps:
    def __init__(self, *, gate=GateOutcome.APPROVED, status="completed", entry="planning"):
        self.plan_ref = PlanRef(uuid4(), 1)
        self.gate = gate
        self.status = status
        self.entry = entry
        self.calls = []
        self.screening_status = "completed"
        self.reading_outcome = ReadingOutcome("empty")
        self.gap_id = uuid4()
        self.gap_action = None
        self.a2 = GateOutcome.PENDING
        self.approval_id, self.snapshot_id, self.finding_id, self.report_id = (uuid4() for _ in range(4))
        self.report_outcome = None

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

    async def screen_all(self, run_id, plan, *, actor_id):
        assert plan == self.plan_ref
        self.calls.append("screening")
        return self.screening_status

    async def read_all(self, run_id, plan, iteration, *, actor_id):
        assert plan == self.plan_ref
        assert iteration == 1
        self.calls.append("reading")
        return self.reading_outcome


    async def assess_gaps(self, run_id, plan, iteration, *, actor_id, reading_result_ids):
        assert plan == self.plan_ref
        assert iteration == 1
        assert reading_result_ids == self.reading_outcome.result_ids
        self.calls.append("gap_check")
        next_action = self.gap_action or (NextAction.PROCEED if reading_result_ids else NextAction.CREATE_DRAFT)
        return GapOutcome("completed", GapAssessmentRef(self.gap_id, 1, iteration, next_action, (), "Saved Gap reason"))


    async def ensure_a2(self, run_id, plan, *, actor_id, expected_assessment_id):
        assert expected_assessment_id == self.gap_id
        self.calls.append("a2")
        return A2Outcome(self.a2, self.approval_id, self.snapshot_id, "Reviewer note")

    async def synthesize(self, run_id, *, actor_id, expected_snapshot_id):
        assert expected_snapshot_id == self.snapshot_id
        self.calls.append("synthesis")
        return FindingsOutcome(self.finding_id)

    async def write_report(self, run_id, *, actor_id, expected_assessment_id, expected_snapshot_id, finding_id, status):
        assert expected_assessment_id == self.gap_id
        if status == "reviewed":
            assert (expected_snapshot_id, finding_id) == (self.snapshot_id, self.finding_id)
        else:
            assert expected_snapshot_id is None and finding_id is None
        self.calls.append(f"report_{status}")
        return self.report_outcome or ReportOutcome(self.report_id, 1, status)


@pytest.mark.parametrize(("gate", "status", "calls", "reason"), [
    (GateOutcome.APPROVED, "completed", ["planning", "a1", "search", "screening", "reading", "gap_check", "report_draft"], None),
    (GateOutcome.PENDING, "completed", ["planning", "a1"], None),
    (GateOutcome.APPROVED, "partial", ["planning", "a1", "search", "screening", "reading", "gap_check", "report_draft"], None),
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
        assert result["stage"] == (RunStage.REPORT if "gap_check" in calls else RunStage.SEARCH)
        assert result["search_status"] == status
    else:
        assert "search_status" not in result


def test_workflow_resumes_directly_at_search():
    steps = FakeSteps(entry="search")
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    assert steps.calls == ["search", "screening", "reading", "gap_check", "report_draft"]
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


@pytest.mark.parametrize("status", ["completed", "failed", "blocked", "over_budget"])
def test_workflow_routes_screening_results(status):
    steps = FakeSteps(entry="screening")
    steps.screening_status = status
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    assert steps.calls == (["screening", "reading", "gap_check", "report_draft"] if status == "completed" else ["screening"])
    assert result["screening_status"] == status
    assert result.get("stop_reason") == (None if status == "completed" else f"screening_{status}")


@pytest.mark.parametrize(("undecided", "entry"), [(0, "reading"), (1, "screening")])
def test_resume_routes_from_search_progress(undecided, entry):
    assert derive_entry(
        RunStatus.SEARCHING, has_plan=True, a1_outcome=GateOutcome.APPROVED,
        search_status=SearchStatus.COMPLETED, undecided_candidates=undecided,
    ) == entry


@pytest.mark.parametrize("status", ["completed", "empty", "failed", "blocked"])
def test_workflow_resumes_directly_at_reading(status):
    steps = FakeSteps(entry="reading")
    result_id, evidence_id, missing_id, failed_id = (uuid4() for _ in range(4))
    if status == "completed":
        steps.reading_outcome = ReadingOutcome(status, (result_id,), (evidence_id,), (missing_id,))
    elif status in ("blocked", "failed"):
        steps.reading_outcome = ReadingOutcome(status, error_code="fixture_error", error_candidate_id=failed_id)
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    succeeded = status in ("completed", "empty")
    downstream = ["a2"] if status == "completed" else ["report_draft"]
    assert steps.calls == (["reading", "gap_check", *downstream] if succeeded else ["reading"])
    assert result["stage"] == {
        "completed": RunStage.A2, "empty": RunStage.REPORT,
        "failed": RunStage.READING, "blocked": RunStage.READING,
    }[status]
    assert result.get("gap_assessment_id") == (steps.gap_id if succeeded else None)
    assert result.get("gap_next_action") == {"completed": "proceed", "empty": "create_draft"}.get(status)
    assert result["reading_status"] == status
    assert result["reading_result_ids"] == ([result_id] if status == "completed" else [])
    assert result["evidence_ids"] == ([evidence_id] if status == "completed" else [])
    assert result["reading_missing_candidate_ids"] == ([missing_id] if status == "completed" else [])
    stopped = status in ("blocked", "failed")
    assert result.get("stop_reason") == (f"reading_{status}" if stopped else None)
    assert result["reading_error_code"] == ("fixture_error" if stopped else None)
    assert result["reading_error_candidate_id"] == (failed_id if stopped else None)


@pytest.mark.parametrize(("gate", "outcome", "reason"), [
    (GateOutcome.PENDING, "waiting_a2", None),
    (GateOutcome.APPROVED, "completed", None),
    (GateOutcome.REVISION, "blocked", "a2_revision_requested"),
    (GateOutcome.REJECTED, "blocked", "a2_rejected"),
    (GateOutcome.STALE, "blocked", "a2_stale"),
])
def test_workflow_routes_a2_decisions(gate, outcome, reason):
    steps = FakeSteps(entry="reading")
    steps.reading_outcome = ReadingOutcome("completed", (uuid4(),), (uuid4(),))
    steps.a2 = gate
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    assert result["workflow_outcome"] == outcome
    assert result.get("stop_reason") == reason
    assert result["a2_approval_id"] == steps.approval_id
    assert result["evidence_snapshot_id"] == steps.snapshot_id
    assert result["a2_decision_reason"] == "Reviewer note"
    if gate == GateOutcome.APPROVED:
        assert steps.calls[-2:] == ["synthesis", "report_reviewed"]
        assert result["report_id"] == steps.report_id
        assert result["report_version"] == 1
    else:
        assert steps.calls[-1] == "a2"
        assert "report_id" not in result


def test_workflow_report_requires_a_committed_artifact():
    steps = FakeSteps(entry="reading")
    steps.report_outcome = ReportOutcome(error_code="report_storage_error", failed=True)
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    assert result["workflow_outcome"] == "failed"
    assert result["stop_reason"] == "report_storage_error"
    assert "report_id" not in result


@pytest.mark.parametrize("action", [NextAction.RETURN_TO_A1, NextAction.RETURN_TO_SEARCH])
def test_workflow_returns_gap_feedback_with_saved_reason(action):
    steps = FakeSteps(entry="reading")
    steps.gap_action = action
    result = asyncio.run(run_workflow(uuid4(), actor_id=uuid4(), steps=steps))
    assert result["workflow_outcome"] == "blocked"
    assert result["gap_next_action"] == action
    assert result["gap_assessment_id"] == steps.gap_id
    assert result["stop_reason"] == "Saved Gap reason"
    assert steps.calls == ["reading", "gap_check"]

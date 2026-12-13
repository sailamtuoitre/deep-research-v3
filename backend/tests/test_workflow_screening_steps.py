import asyncio
from contextlib import nullcontext
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.module_screening.agent import CriterionRef, ScreeningAgent, ScreeningContext, ScreeningProposal
from app.module_screening.domain import DecisionMarker
from app.shared.llm import LLMProviderError, LLMSchemaError, LLMTimeoutError, ProposalRejected
from app.workflow.nodes import PlanRef
from app.workflow.steps import ServiceSteps


def run_screening(*, total=2, abstract="Text", error=None, max_candidates=100, remaining=1, initial=2):
    run_id, actor_id, plan_id, one, two = (uuid4() for _ in range(5))
    settings = Settings(
        _env_file=None, database_url="postgresql://localhost/test",
        screening_agent="llm", screening_max_candidates=max_candidates,
    )
    agent = ScreeningAgent(AsyncMock())
    agent.propose = AsyncMock(side_effect=error)
    steps = ServiceSteps(nullcontext, settings=settings, screening_agent=agent)
    ctx = ScreeningContext(candidate_id=one, title="Title", abstract=abstract,
                           criteria=[CriterionRef(id="custom", text="text")])
    root = "app.module_screening.service."
    with (
        patch(root + "list_undecided", return_value=[one, two]),
        patch(root + "count_plan_candidates", return_value=total),
        patch(root + "build_agent_context", return_value=(ctx, DecisionMarker(plan_id, 0))) as build,
        patch(root + "record_agent_decision") as record,
        patch(root + "count_undecided", side_effect=[initial, remaining]) as count,
    ):
        status = asyncio.run(steps.screen_all(run_id, PlanRef(plan_id, 1), 1, actor_id=actor_id))
    return status, agent.propose, build, record, count


def test_budget_precedes_agent_writes_and_context():
    status, propose, build, record, count = run_screening(max_candidates=1)
    assert status == "over_budget"
    count.assert_called_once()
    for operation in (propose, build, record):
        operation.assert_not_called()


def test_missing_abstract_uses_rule_and_reads_final_progress():
    status, propose, build, record, count = run_screening(abstract=None, remaining=0)
    assert status == "completed"
    propose.assert_not_called()
    assert record.call_count == 2
    assert record.call_args.kwargs["source"] == "rule"
    assert record.call_args.kwargs["proposal"] == ScreeningProposal(decision="uncertain", reason="abstract_missing")
    assert build.call_args.kwargs["max_abstract_chars"] == 3000
    assert count.call_count == 2


@pytest.mark.parametrize(("error", "calls"), [
    (ProposalRejected("invalid"), 4),
    (LLMTimeoutError("timeout"), 2),
    (LLMSchemaError("schema"), 2),
    (LLMProviderError("unavailable"), 1),
])
def test_technical_failures_keep_candidates_undecided(error, calls):
    status, propose, _, record, count = run_screening(error=error)
    assert status == "failed"
    assert propose.await_count == calls
    record.assert_not_called()
    assert count.call_count == (1 if isinstance(error, LLMProviderError) else 2)


def test_completed_plan_ignores_lowered_budget():
    status, propose, build, record, count = run_screening(max_candidates=1, initial=0)
    assert status == "completed"
    count.assert_called_once()
    build.assert_not_called()
    propose.assert_not_called()
    record.assert_not_called()

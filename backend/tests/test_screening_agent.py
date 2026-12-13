import asyncio
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.module_screening.agent import (
    CriterionRef, FixedScreeningAgent, ScreeningAgent, ScreeningContext, ScreeningProposal,
)
from app.shared.llm import LLMResult, LLMSchemaError, ProposalRejected


def context():
    return ScreeningContext(
        candidate_id=uuid4(), title="Example title", abstract="Example abstract",
        criteria=[CriterionRef(id="custom:7", text="Relevant criterion")],
    )


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    async def generate(self, request, output_type):
        self.requests.append(request)
        try:
            proposal = output_type.model_validate(self.payload)
        except ValidationError as error:
            raise LLMSchemaError("Invalid fixture schema") from error
        return LLMResult(proposal, "fake", 12)


def test_screening_agent_only_sends_screening_data():
    ctx = context()
    llm = FakeLLM({"decision": "include", "criterion_ids": ["custom:7"], "reason": "Matches"})
    result = asyncio.run(ScreeningAgent(llm).propose(ctx))

    assert result.output.decision == "include"
    request, = llm.requests
    assert request.prompt_version == "screening.v1"
    assert json.loads(request.data) == {
        "title": ctx.title, "abstract": ctx.abstract,
        "criteria": [{"id": "custom:7", "text": "Relevant criterion"}],
    }


@pytest.mark.parametrize("payload", [
    {"decision": "invalid", "reason": "Example"},
    {"decision": "uncertain", "reason": ""},
    {"decision": "uncertain", "reason": "x" * 501},
])
def test_screening_agent_retries_invalid_schema(payload):
    llm = FakeLLM(payload)
    with pytest.raises(LLMSchemaError):
        asyncio.run(ScreeningAgent(llm, retries=1).propose(context()))
    assert len(llm.requests) == 2


@pytest.mark.parametrize(("decision", "criterion_ids"), [
    ("include", ["unknown"]),
    ("include", []),
    ("exclude", []),
])
def test_screening_agent_rejects_invalid_proposal_without_retry(decision, criterion_ids):
    llm = FakeLLM({"decision": decision, "criterion_ids": criterion_ids, "reason": "Example"})
    with pytest.raises(ProposalRejected):
        asyncio.run(ScreeningAgent(llm).propose(context()))
    assert len(llm.requests) == 1


def test_uncertain_can_omit_criteria():
    llm = FakeLLM({"decision": "uncertain", "reason": "Insufficient evidence"})
    assert not asyncio.run(ScreeningAgent(llm).propose(context())).output.criterion_ids


def test_fixed_agent_returns_first_criterion():
    agent = FixedScreeningAgent()
    result = asyncio.run(agent.propose(context()))
    assert agent.prompt_version == "fixed.v1"
    assert result == LLMResult(
        ScreeningProposal(decision="include", criterion_ids=["custom:7"], reason="fixture"),
        "fixed", 0,
    )

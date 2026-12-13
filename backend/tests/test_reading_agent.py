import asyncio
import json
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from app.module_Reading.agent import EvidenceProposal, ReadingAgent, ReadingContext, ReadingProposal, SubQuestionRef
from app.module_Reading.schemas import FullTextResponse, Locator, Passage, PdfLocator
from app.shared.adapter.groq import GroqLLM
from app.shared.llm import ProposalRejected


EXCERPT = "The Trial included 20 participants."
SOURCE_HASH = "a" * 64


def make_context(locator=None):
    source = FullTextResponse(
        candidate_id=UUID(int=1),
        source_url="https://example.org/paper",
        source_version=None,
        source_hash=SOURCE_HASH,
        passages=[Passage(locator=locator or PdfLocator(page=5), text=EXCERPT)],
    )
    return ReadingContext.from_full_text(source, [SubQuestionRef(id="sq1", text="How many participants?")])


@pytest.mark.parametrize(
    ("locator", "page", "paragraph"),
    [(PdfLocator(page=5), 5, None), (Locator(paragraph=3, section=["Results"]), None, 3)],
)
def test_context_keeps_source_locator_for_evidence(locator, page, paragraph):
    context = make_context(locator)
    request = context.evidence_request(
        EvidenceProposal(passage_id="p1", excerpt="20  participants.", subquestion_ids=["sq1"])
    )

    assert context.model_dump()["passages"] == [{"id": "p1", "text": EXCERPT}]
    assert (request.source_hash, request.page, request.paragraph) == (SOURCE_HASH, page, paragraph)
    assert request.excerpt == "20 participants."


@pytest.mark.parametrize("excerpt", [" \t\n", "the trial included 20 participants.", "200 participants."])
def test_evidence_request_rejects_non_verbatim_excerpt(excerpt):
    with pytest.raises(ProposalRejected):
        make_context().evidence_request(EvidenceProposal(passage_id="p1", excerpt=excerpt, subquestion_ids=["sq1"]))


def test_context_rejects_duplicate_passage_ids():
    context = make_context().model_dump()
    context["passages"].append({"id": "p1", "text": "Different passage."})
    with pytest.raises(ValidationError, match="Passage IDs"):
        ReadingContext.model_validate(context)


@pytest.mark.parametrize("reason", [None, " \t"])
def test_missing_evidence_requires_a_non_blank_reason(reason):
    with pytest.raises(ValidationError):
        ReadingProposal(missing_reason=reason)


def test_reading_retries_conflicting_output_but_propagates_proposal_rejected():
    async def check():
        context = make_context()
        valid_evidence = {"passage_id": "p1", "excerpt": "20 participants.", "subquestion_ids": ["sq1"]}
        responses = iter([
            {"evidences": [valid_evidence], "missing_reason": "No evidence."},
            {"evidences": [], "missing_reason": "  No matching design.  "},
            {"evidences": [{**valid_evidence, "passage_id": "unknown"}]},
        ])
        calls = []

        def respond(request):
            calls.append(request)
            data = json.loads(json.loads(request.content)["messages"][1]["content"])
            assert data["passages"] == [{"id": "p1", "text": EXCERPT}]
            return httpx.Response(200, json={"choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(next(responses))}},
            ]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            agent = ReadingAgent(GroqLLM(client, api_key="test-key", model="test-model"))
            result = await agent.propose(context)
            assert result.output.evidences == []
            assert result.output.missing_reason == "No matching design."
            assert len(calls) == 2

            with pytest.raises(ProposalRejected):
                await agent.propose(context)
            assert len(calls) == 3

    asyncio.run(check())

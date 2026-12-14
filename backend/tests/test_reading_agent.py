import asyncio
import json
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from app.module_Reading.agent import (
    EvidenceProposal, Passage as AgentPassage, ReadingAgent, ReadingContext, ReadingProposal, ReadingSelection, SpanSelection, validate_reading,
)
from app.module_Reading.domain import normalize_text
from app.module_Reading.schemas import FullTextResponse, Locator, Passage, PdfLocator
from app.module_Reading.service import PassageIndex, _verify_proposal
from app.shared.adapter.groq import GroqLLM
from app.shared.llm import LLMProviderError, LLMRequestTooLarge, LLMResult, ProposalRejected


EXCERPT = "The Trial included 20 participants."
SOURCE_HASH = "a" * 64


def make_source(locator=None):
    return FullTextResponse(
        candidate_id=UUID(int=1),
        source_url="https://example.org/paper",
        source_version=None,
        source_hash=SOURCE_HASH,
        passages=[Passage(locator=locator or PdfLocator(page=5), text=EXCERPT)],
    )


def make_context(locator=None):
    source = make_source(locator)
    return ReadingContext.from_passages(
        candidate_id=str(source.candidate_id), source_hash=source.source_hash,
        passages=PassageIndex.from_full_text(source).passages,
        subquestions=[{"id": "sq1", "text": "How many participants?"}],
    )


@pytest.mark.parametrize("locator", [PdfLocator(page=5), Locator(paragraph=3, section=["Results"])])
def test_index_stores_locator_outside_agent_context(locator):
    index = PassageIndex.from_full_text(make_source(locator))
    context = make_context(locator)
    assert index.locators == {"p1": locator}
    assert context.source_hash == SOURCE_HASH
    assert context.model_dump()["passages"] == [{"id": "p1", "text": EXCERPT}]
    assert set(type(context.passages[0]).model_fields) == {"id", "text"}


@pytest.mark.parametrize("excerpt", [" \t\n", "the trial included 20 participants.", "200 participants."])
def test_agent_rejects_non_verbatim_excerpt(excerpt):
    proposal = ReadingProposal(
        evidences=[EvidenceProposal(passage_id="p1", excerpt=excerpt, subquestion_ids=["sq1"])],
    )
    with pytest.raises(ProposalRejected):
        validate_reading(proposal, make_context())


def test_context_rejects_duplicate_passage_ids():
    context = make_context().model_dump()
    context["passages"].append({"id": "p1", "text": "Different passage."})
    with pytest.raises(ValidationError, match="Passage IDs"):
        ReadingContext.model_validate(context)


@pytest.mark.parametrize("reason", [None, " \t"])
def test_missing_evidence_requires_a_non_blank_reason(reason):
    with pytest.raises(ValidationError):
        ReadingProposal(missing_reason=reason)


def test_reading_repairs_invalid_schema_and_rejects_unknown_span_after_one_retry():
    async def check():
        context = make_context()
        valid_evidence = {"span_ids": ["p1:s1"], "subquestion_ids": ["sq1"]}
        responses = iter([
            {"evidences": [valid_evidence], "missing_reason": "No evidence."},
            {"evidences": [], "missing_reason": "  No matching design.  "},
            {"evidences": [{**valid_evidence, "span_ids": ["unknown"]}]},
            {"evidences": [{**valid_evidence, "span_ids": ["unknown"]}]},
        ])
        calls = []

        def respond(request):
            calls.append(request)
            data = json.loads(json.loads(request.content)["messages"][1]["content"])
            assert data["passages"] == [{"id": "p1", "spans": [{"id": "p1:s1", "text": EXCERPT}]}]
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
            assert len(calls) == 4
            assert "previous selection was invalid" in json.loads(calls[-1].content)["messages"][0]["content"]

    asyncio.run(check())


def test_batches_keep_original_paragraphs_and_compare_methods_and_results():
    passages = [
        AgentPassage(id="p1", text="82 people were randomized. " + "Methods context. " * 115),
        AgentPassage(id="p2", text="41 people completed the trial. " + "Results context. " * 115),
        AgentPassage(id="p3", text="Additional outcomes. " + "Outcome context. " * 115),
    ]
    context = make_context().model_copy(update={
        "passages": passages,
        "paper_title": "Trial",
        "sections": {"p1": ("Methods",), "p2": ("Results",), "p3": ("Results",)},
    })
    rechecks = []

    class LLM:
        async def generate(self, request, output_type):
            data = json.loads(request.data)
            ids = [item["id"] for item in data["passages"]]
            assert data["paper_title"] == "Trial"
            assert data["subquestions"] == [{"id": "sq1", "text": "How many participants?"}]
            for item in data["passages"]:
                assert "".join(span["text"] for span in item["spans"]) == next(
                    passage.text for passage in passages if passage.id == item["id"]
                )
                assert data["sections"][item["id"]] == list(context.sections[item["id"]])
            if "Compare the original paragraphs" in request.system:
                rechecks.append(ids)
                ids = ["p1"]
            evidence = [
                SpanSelection(span_ids=[f"{item}:s1"], subquestion_ids=["sq1"])
                for item in ids if item in {"p1", "p2"}
            ]
            return LLMResult(ReadingSelection(evidences=evidence, missing_reason=None if evidence else "No excerpt."),
                             "test", 1)

    result = asyncio.run(ReadingAgent(LLM(), max_input_bytes=6500).propose(context))
    assert rechecks == [["p1", "p2"]]
    assert [item.passage_id for item in result.output.evidences] == ["p1"]


def test_413_splits_only_the_rejected_batch_and_merges_evidence():
    context = make_context().model_copy(update={
        "passages": [AgentPassage(id=f"p{index}", text=EXCERPT) for index in range(1, 5)],
    })
    calls = []

    def respond(request):
        body = json.loads(request.content)
        ids = [item["id"] for item in json.loads(body["messages"][1]["content"])["passages"]]
        calls.append(ids)
        if len(ids) == 4:
            return httpx.Response(413, json={"error": {"code": "rate_limit_exceeded", "type": "tokens"}})
        output = {"evidences": [{"span_ids": [f"{item}:s1"], "subquestion_ids": ["sq1"]}
                                for item in ids]}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(output),
        }}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await ReadingAgent(GroqLLM(client, api_key="test", model="test")).propose(context)

    result = asyncio.run(run())
    assert calls == [["p1", "p2", "p3", "p4"], ["p1", "p2"], ["p3", "p4"]]
    assert [item.passage_id for item in result.output.evidences] == ["p1", "p2", "p3", "p4"]


def test_long_section_reuses_boundary_paragraph_without_duplicate_evidence():
    passages = [AgentPassage(id=f"p{index}", text=EXCERPT + " Context." * 160) for index in range(1, 5)]
    context = make_context().model_copy(update={
        "passages": passages,
        "sections": {item.id: ("Results",) for item in passages},
    })
    observed = []

    class LLM:
        async def generate(self, request, output_type):
            ids = [item["id"] for item in json.loads(request.data)["passages"]]
            observed.append(ids)
            evidence = [SpanSelection(span_ids=[f"{item}:s1"], subquestion_ids=["sq1"]) for item in ids]
            return LLMResult(ReadingSelection(evidences=evidence), "test", 1)

    result = asyncio.run(ReadingAgent(LLM(), max_input_bytes=5200).propose(context))
    assert observed == [["p1", "p2"], ["p2", "p3"], ["p3", "p4"]]
    assert [item.passage_id for item in result.output.evidences] == ["p1", "p2", "p3", "p4"]


def test_groq_retry_after_retries_the_same_reading_batch():
    bodies = []

    def respond(request):
        bodies.append(request.content)
        if len(bodies) <= 2:
            return httpx.Response(429, headers={"retry-after": "0"})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": '{"missing_reason":"No matching excerpt."}',
        }}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await ReadingAgent(GroqLLM(client, api_key="test", model="test")).propose(make_context())

    assert asyncio.run(run()).output.missing_reason == "No matching excerpt."
    assert len(bodies) == 3
    assert bodies[0] == bodies[1] == bodies[2]


def test_unfinished_batch_fails_the_paper():
    class LLM:
        async def generate(self, request, output_type):
            passages = json.loads(request.data)["passages"]
            if len(passages) > 1:
                raise LLMRequestTooLarge("Must split.")
            if passages[0]["id"] == "p2":
                raise LLMProviderError("Provider unavailable.")
            return LLMResult(ReadingSelection(missing_reason="No matching excerpt in p1."), "test", 0)

    context = make_context().model_copy(update={
        "passages": [AgentPassage(id="p1", text=EXCERPT), AgentPassage(id="p2", text=EXCERPT)],
    })
    with pytest.raises(LLMProviderError, match="Provider unavailable"):
        asyncio.run(ReadingAgent(LLM()).propose(context))


@pytest.mark.parametrize("filler", ["Context before the result. " * 210, "\u4e2d" * 1900])
def test_long_pdf_page_is_split_and_evidence_maps_to_the_original_page(filler):
    locator = PdfLocator(page=5)
    source = make_source(locator)
    source.passages[0].text = filler + " " + EXCERPT
    index = PassageIndex.from_full_text(source)
    context = make_context().model_copy(update={
        "passages": index.passages,
        "pdf_page_ids": frozenset(index.locators),
        "sections": {"p1": ("Page 5",)},
    })
    seen = {}
    cited_ids = []

    class LLM:
        async def generate(self, request, output_type):
            data = json.loads(request.data)
            assert "pdf_page_ids" not in data
            size = len(request.data.encode("utf-8")) + len(request.system.encode("utf-8"))
            size += len(json.dumps(output_type.model_json_schema(), ensure_ascii=False).encode("utf-8"))
            assert size <= 6500
            evidences = []
            for passage in data["passages"]:
                text = "".join(span["text"] for span in passage["spans"])
                seen[passage["id"]] = text
                assert len(text) <= 1800
                assert text in source.passages[0].text
                assert data["sections"][passage["id"]] == ["Page 5"]
                for span in passage["spans"]:
                    if EXCERPT in span["text"]:
                        cited_ids.append(passage["id"])
                        evidences.append(SpanSelection(span_ids=[span["id"]], subquestion_ids=["sq1"]))
            return LLMResult(
                ReadingSelection(evidences=evidences, missing_reason=None if evidences else "No matching evidence."),
                "fixture", 0,
            )

    output = asyncio.run(ReadingAgent(LLM()).propose(context)).output

    assert len(seen) > 1
    assert cited_ids and all(item.startswith("p1-part-") for item in cited_ids)
    assert output.evidences[0].passage_id == "p1"
    [(page, excerpt, questions)] = _verify_proposal(index, output, {"sq1"})
    assert page == locator
    assert EXCERPT in excerpt
    assert excerpt in normalize_text(source.passages[0].text)
    assert questions == ["sq1"]


def test_repair_resolves_consecutive_spans_from_original_text():
    text = "A" * 295 + ". " + "B" * 295 + ". " + "C" * 295 + "."
    context = make_context().model_copy(update={"passages": [AgentPassage(id="p1", text=text)]})
    requests = []

    class LLM:
        async def generate(self, request, output_type):
            requests.append(request)
            spans = json.loads(request.data)["passages"][0]["spans"]
            ids = [spans[0]["id"], spans[2 if len(requests) == 1 else 1]["id"]]
            return LLMResult(ReadingSelection(evidences=[
                SpanSelection(span_ids=ids, subquestion_ids=["sq1"]),
            ]), "test", 1)

    result = asyncio.run(ReadingAgent(LLM()).propose(context))
    assert len(requests) == 2
    assert requests[0].data == requests[1].data
    assert result.output.evidences == [
        EvidenceProposal(passage_id="p1", excerpt=text[:594].strip(), subquestion_ids=["sq1"]),
    ]

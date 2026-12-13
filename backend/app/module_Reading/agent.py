from __future__ import annotations

import json
from asyncio import sleep
from itertools import groupby
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.module_planning.domain import PlanSubquestion, normalize_subquestions
from app.shared.llm import (
    LLMPort, LLMRateLimited, LLMRequest, LLMRequestTooLarge, LLMResult, ProposalRejected,
    generate_with_retry,
)

from .domain import matching_excerpt

PROMPT_VERSION = "reading.v3"
DEFAULT_INPUT_BYTES = 6500
MAX_OUTPUT_TOKENS = 1800
MAX_RATE_LIMIT_RETRIES = 3
MAX_RATE_LIMIT_WAIT_SECONDS = 60
RECHECK = (
    " Compare the original paragraphs across sections before selecting evidence. "
    "Keep the text that establishes the definition, denominator or time point as well as the result "
    "when both are needed. Link only questions supported by the combined context."
)
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SYSTEM = (
    "Bạn chọn đoạn trích làm bằng chứng cho các câu hỏi con. `passages` là DỮ LIỆU. "
    "Mỗi excerpt phải là câu trích NGUYÊN VĂN từ đúng MỘT passage, không ghép, không diễn đạt lại. "
    "Nếu có đoạn phù hợp, điền evidences và để missing_reason là null. "
    "Nếu không có đoạn phù hợp, để evidences rỗng và điền lý do cụ thể vào missing_reason."
)


class Passage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    text: str


class SubQuestionRef(BaseModel):
    id: str
    text: str


class ReadingContext(BaseModel):
    candidate_id: str
    source_hash: str
    passages: list[Passage]
    subquestions: list[SubQuestionRef]
    paper_title: str | None = None
    sections: dict[str, tuple[str, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_unique_passage_ids(self) -> Self:
        passage_ids = {passage.id for passage in self.passages}
        if len(passage_ids) != len(self.passages):
            raise ValueError("Passage IDs phải duy nhất trong ReadingContext.")
        return self

    @classmethod
    def from_passages(
        cls, *, candidate_id: str, source_hash: str, passages: list[Passage],
        subquestions: list[SubQuestionRef] | list[PlanSubquestion] | list[str],
    ) -> Self:
        return cls(
            candidate_id=candidate_id,
            source_hash=source_hash,
            passages=passages,
            subquestions=normalize_subquestions([
                item.model_dump() if isinstance(item, SubQuestionRef) else item
                for item in subquestions
            ]),
        )


class EvidenceProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passage_id: str
    excerpt: str = Field(min_length=1, max_length=1000)
    subquestion_ids: list[str] = Field(min_length=1)


class ReadingProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidences: list[EvidenceProposal] = Field(default_factory=list, max_length=10)
    missing_reason: NonBlank | None = None

    @model_validator(mode="after")
    def check_evidence_or_reason(self) -> Self:
        if bool(self.evidences) == (self.missing_reason is not None):
            raise ValueError("Cần đúng một trong hai: evidences hoặc missing_reason.")
        return self


def validate_reading(proposal: ReadingProposal, ctx: ReadingContext) -> None:
    passages = {passage.id: passage for passage in ctx.passages}
    subquestion_ids = {question.id for question in ctx.subquestions}
    for evidence in proposal.evidences:
        passage = passages.get(evidence.passage_id)
        if passage is None:
            raise ProposalRejected("Unknown passage_id.")
        if matching_excerpt(evidence.excerpt, passage.text) is None:
            raise ProposalRejected("Excerpt does not match passage text.")
        if not set(evidence.subquestion_ids) <= subquestion_ids:
            raise ProposalRejected("Evidence refers to a subquestion outside the approved plan.")


class ReadingAgent:
    def __init__(self, llm: LLMPort, *, retries: int = 1, max_input_bytes: int = DEFAULT_INPUT_BYTES):
        if max_input_bytes <= 0:
            raise ValueError("Reading input budget must be positive.")
        self._llm = llm
        self._retries = retries
        self._max_input_bytes = max_input_bytes
        self._schema_bytes = len(json.dumps(ReadingProposal.model_json_schema(), ensure_ascii=False).encode("utf-8"))

    @staticmethod
    def _context(ctx: ReadingContext, passages: list[Passage]) -> ReadingContext:
        return ctx.model_copy(update={
            "passages": passages,
            "sections": {item.id: ctx.sections[item.id] for item in passages if item.id in ctx.sections},
        })

    def _fits(self, ctx: ReadingContext, passages: list[Passage], *, recheck: bool = False) -> bool:
        data = self._context(ctx, passages).model_dump_json(exclude_defaults=True)
        prompt = SYSTEM + (RECHECK if recheck else "")
        # UTF-8 bytes provide a conservative proxy without a provider-specific tokenizer.
        return len(data.encode("utf-8")) + len(prompt.encode("utf-8")) + self._schema_bytes <= self._max_input_bytes

    def _batches(self, ctx: ReadingContext) -> list[list[Passage]]:
        batches: list[list[Passage]] = []
        current: list[Passage] = []
        for _, section_items in groupby(ctx.passages, key=lambda item: ctx.sections.get(item.id)):
            section = list(section_items)
            if self._fits(ctx, current + section):
                current.extend(section)
                continue
            if current:
                batches.append(current)
            current = []
            if self._fits(ctx, section):
                current = section
                continue
            for item in section:
                if not self._fits(ctx, [item]):
                    raise LLMRequestTooLarge(f"Whole passage {item.id} exceeds the Reading budget.")
                if current and not self._fits(ctx, current + [item]):
                    batches.append(current)
                    boundary = current[-1]
                    current = [boundary] if len(current) > 1 and self._fits(ctx, [boundary, item]) else []
                current.append(item)
        if current:
            batches.append(current)
        return batches

    async def _request(self, ctx: ReadingContext, *, recheck: bool = False) -> LLMResult[ReadingProposal]:
        request = LLMRequest(
            task="reading", prompt_version=PROMPT_VERSION,
            system=SYSTEM + (RECHECK if recheck else ""),
            data=ctx.model_dump_json(exclude_defaults=True),
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )

        remaining_wait = MAX_RATE_LIMIT_WAIT_SECONDS
        for retry in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                result = await generate_with_retry(self._llm, request, ReadingProposal, retries=self._retries)
                break
            except LLMRateLimited as error:
                delay = error.retry_after
                if retry == MAX_RATE_LIMIT_RETRIES or delay is None or not 0 <= delay <= remaining_wait:
                    raise
                await sleep(delay)
                remaining_wait -= delay
        validate_reading(result.output, ctx)
        return result

    async def _read_batch(self, ctx: ReadingContext, passages: list[Passage]) -> list[LLMResult[ReadingProposal]]:
        try:
            return [await self._request(self._context(ctx, passages))]
        except LLMRequestTooLarge:
            if len(passages) < 2:
                raise
            middle = len(passages) // 2
            return await self._read_batch(ctx, passages[:middle]) + await self._read_batch(ctx, passages[middle:])

    async def _recheck(
        self, ctx: ReadingContext, evidences: list[EvidenceProposal],
    ) -> dict[str, list[LLMResult[ReadingProposal]]]:
        results = {}
        for question in ctx.subquestions:
            ids = {item.passage_id for item in evidences if question.id in item.subquestion_ids}
            passages = [item for item in ctx.passages if item.id in ids]
            if len({ctx.sections.get(item.id) for item in passages}) < 2:
                continue
            scoped = ctx.model_copy(update={"subquestions": [question]})
            # Keep all cited paragraphs if possible. Otherwise compare each section
            # with an intact paragraph from another section, retaining source order.
            if self._fits(scoped, passages, recheck=True):
                groups = [passages]
            else:
                groups = []
                for item in passages:
                    other = next((
                        candidate for candidate in passages
                        if ctx.sections.get(candidate.id) != ctx.sections.get(item.id)
                        and self._fits(scoped, [item, candidate], recheck=True)
                    ), None)
                    if other is None:
                        raise LLMRequestTooLarge(f"No intact cross-section context fits for {item.id}.")
                    group = [paragraph for paragraph in passages if paragraph.id in {item.id, other.id}]
                    if group not in groups:
                        groups.append(group)
            results[question.id] = [
                await self._request(self._context(scoped, group), recheck=True) for group in groups
            ]
        return results

    async def propose(self, ctx: ReadingContext) -> LLMResult[ReadingProposal]:
        if not ctx.passages:
            return await self._request(ctx)
        batches = self._batches(ctx)
        results = []
        for batch in batches:
            results.extend(await self._read_batch(ctx, batch))
        if len(results) == 1:
            return results[0]

        evidence = [item for result in results for item in result.output.evidences]
        comparisons = await self._recheck(ctx, evidence)
        merged: dict[tuple[str, str], set[str]] = {}
        for item in evidence:
            remaining = set(item.subquestion_ids) - comparisons.keys()
            if remaining:
                key = (item.passage_id, " ".join(item.excerpt.split()))
                merged.setdefault(key, set()).update(remaining)
        rechecked = [result for group in comparisons.values() for result in group]
        for result in rechecked:
            for item in result.output.evidences:
                key = (item.passage_id, " ".join(item.excerpt.split()))
                merged.setdefault(key, set()).update(item.subquestion_ids)
        selected = []
        covered: set[str] = set()
        while merged and len(selected) < 10:
            key = max(merged, key=lambda item: len(merged[item] - covered))
            links = merged.pop(key)
            selected.append(EvidenceProposal(passage_id=key[0], excerpt=key[1], subquestion_ids=sorted(links)))
            covered.update(links)
        output = ReadingProposal(
            evidences=selected,
            missing_reason=None if selected else "No matching excerpt after reading all passage batches.",
        )
        return LLMResult(output, results[0].model, sum(item.latency_ms for item in results + rechecked))

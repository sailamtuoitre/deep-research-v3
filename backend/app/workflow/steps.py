from collections.abc import Callable
from logging import getLogger
from typing import Literal, TypeVar
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.module_Gap_Check import service as gap_service
from app.module_Gap_Check.domain import GapCheckConflict, GapPolicy
from app.module_Reading import service as reading_service
from app.module_Reading.adapters.sources import ReadingSources
from app.module_Reading.agent import ReadingAgent
from app.module_Reading.domain import FullTextError, ReadingBlocked, ReadingConflict
from app.module_Reading.ports import FullTextProvider
from app.module_screening import service as screening_service
from app.module_screening.agent import FixedScreeningAgent, ScreeningAgent, ScreeningProposal
from app.module_screening.domain import CandidateNotFound, ScreeningConflict, StaleScreeningContext
from app.shared.adapter.groq import create_groq_llm
from app.shared.llm import LLMError, LLMProviderError, LLMSchemaError, LLMTimeoutError, ProposalRejected
from app.module_Approval import service as approval
from app.module_Approval.domain import ApprovalConflict, GateOutcome, GateView
from app.module_planning.agent import PlanningAgent
from app.module_planning.service import PlanningService, create_initial_plan
from app.module_report import service as report_service
from app.module_report.domain import ReportConflict
from app.module_report.schemas import ReportCreate, ReportStatus
from app.module_synthesis import service as synthesis_service
from app.module_synthesis.domain import SynthesisConflict
from app.module_synthesis.schemas import FindingsCreate
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunRuleViolation, RunStatus

from app.module_search import service as search_service
from app.module_search.adapters.arxiv import ArxivSource
from app.module_search.adapters.europe_pmc import EuropePmcSource
from app.module_search.domain import MAX_ATTEMPTS_PER_PAIR, SearchConflict, SearchStatus
from app.module_search.ports import SearchSourcePort

from .nodes import GateInfo, PlanRef
from .state import A2Outcome, FindingsOutcome, GapOutcome, ReadingOutcome, ReportOutcome, RunStage, WorkflowState


logger = getLogger(__name__)
T = TypeVar("T")


def derive_entry(
    status: RunStatus, *, has_plan: bool, a1_outcome: GateOutcome | None = None,
    search_status: SearchStatus | None = None,
    undecided_candidates: int | None = None,
) -> Literal["planning", "a1_gate", "search", "screening", "reading", "stop"]:
    if status == RunStatus.CREATED and not has_plan:
        return "planning"
    if has_plan and status in (RunStatus.PENDING_A1, RunStatus.PLAN_REVISION_REQUESTED):
        return "a1_gate"
    if has_plan and status in (RunStatus.READY_FOR_SEARCH, RunStatus.SEARCHING):
        if a1_outcome == GateOutcome.APPROVED:
            if search_status in (SearchStatus.COMPLETED, SearchStatus.PARTIAL):
                return "reading" if undecided_candidates == 0 else "screening"
            return "search"
    return "stop"


class ServiceSteps:
    def __init__(
        self, session_factory: Callable[[], Session], *, agent: PlanningAgent | None = None,
        search_sources: dict[str, SearchSourcePort] | None = None,
        settings: Settings | None = None,
        screening_agent: ScreeningAgent | FixedScreeningAgent | None = None,
        reading_provider: FullTextProvider | None = None,
        reading_agent: ReadingAgent | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._reading_provider = reading_provider
        self._reading_agent = reading_agent
        self._settings = settings if settings is not None else get_settings()
        if self._settings.screening_agent == "llm" and not isinstance(screening_agent, ScreeningAgent):
            raise ValueError("SCREENING_AGENT=llm requires an injected ScreeningAgent.")
        self._screening_agent = screening_agent if self._settings.screening_agent == "llm" else FixedScreeningAgent()
        self._planning = PlanningService(session_factory)
        self._agent = agent
        self._search_sources = search_sources if search_sources is not None else {
            "europe_pmc": EuropePmcSource(), "arxiv": ArxivSource(),
        }

    @classmethod
    def from_groq(
        cls, session_factory: Callable[[], Session], client: AsyncClient, *,
        settings: Settings | None = None,
    ) -> "ServiceSteps":
        """Build the workflow with the same stage keys as the API."""
        settings = settings if settings is not None else get_settings()
        keys = settings.groq_stage_keys()
        if settings.screening_agent == "llm" and "screening" not in keys:
            raise ValueError("SCREENING_AGENT=llm requires GROQ_API_KEY2 or GROQ_API_KEY.")
        llm = create_groq_llm(client, settings=settings)
        return cls(
            session_factory, settings=settings,
            agent=PlanningAgent(llm) if "planning" in keys else None,
            screening_agent=ScreeningAgent(llm) if settings.screening_agent == "llm" else None,
            reading_provider=ReadingSources(),
            reading_agent=ReadingAgent(llm) if "reading" in keys else None,
        )

    def _read_run(self, run_id: UUID, actor_id: UUID) -> Run:
        with self._session_factory() as db:
            return runs.get_run(db, caller_id=actor_id, run_id=run_id)

    async def load_state(self, run_id: UUID, *, actor_id: UUID) -> WorkflowState:
        run = await run_in_threadpool(self._read_run, run_id, actor_id)
        plan = await self._planning.get_current_plan(run_id, actor_id=actor_id)

        if plan is None and run.status not in (RunStatus.CREATED, RunStatus.CANCELLED):
            raise RunRuleViolation(f"Run {run_id} has status {run.status.value} but no current plan.")

        gate = None
        search_status = None
        undecided_candidates = None
        iteration = 1
        if run.status in (RunStatus.READY_FOR_SEARCH, RunStatus.SEARCHING) and plan is not None:
            resolved = await run_in_threadpool(self._read_a1, run_id, actor_id)
            if resolved.plan_id == plan.id:
                gate = resolved
                if gate.outcome == GateOutcome.APPROVED:
                    progress = await run_in_threadpool(
                        self._in_session, search_service.get_search_progress,
                        run_id=run_id, caller_id=actor_id, plan_id=plan.id, iteration=iteration,
                    )
                    search_status = progress.status
                    if search_status in (SearchStatus.COMPLETED, SearchStatus.PARTIAL):
                        kwargs = dict(run_id=run_id, caller_id=actor_id, plan_id=plan.id)
                        try:
                            undecided_candidates = await run_in_threadpool(
                                self._in_session, screening_service.count_undecided, **kwargs,
                            )
                        except (ApprovalConflict, ScreeningConflict):
                            undecided_candidates = None

        state = WorkflowState(
            run_id=run_id,
            iteration=iteration,
            entry=derive_entry(
                run.status, has_plan=plan is not None, a1_outcome=gate.outcome if gate else None,
                search_status=search_status, undecided_candidates=undecided_candidates,
            ),
        )
        if run.stage is not None:
            state["stage"] = RunStage(run.stage)
        if plan is not None:
            state["plan_id"] = plan.id
            state["plan_version"] = plan.version
            state.setdefault("stage", RunStage.PLANNING)
        if gate is not None:
            state["approval_outcome"] = gate.outcome
            state["approval_id"] = gate.approval_id
            state["snapshot_id"] = gate.snapshot_id
        if search_status is not None:
            state["search_status"] = search_status.value
        if state["entry"] == "reading":
            state["screening_status"] = "completed"
        return state

    async def plan(self, run_id: UUID, *, actor_id: UUID) -> PlanRef:
        with self._session_factory() as db:
            plan, _ = await create_initial_plan(
                db, caller_id=actor_id, run_id=run_id, agent=self._agent
            )
        return PlanRef(plan.id, plan.version)

    def _read_a1(self, run_id: UUID, actor_id: UUID) -> GateView:
        with self._session_factory() as db:
            return approval.resolve_gate(db, run_id, "A1", actor_id=actor_id)

    def _ensure_a1(self, run_id: UUID, plan_id: UUID, actor_id: UUID) -> GateInfo:
        with self._session_factory() as db:
            gate = approval.get_or_create_a1(db, run_id, plan_id, actor_id=actor_id)
        return GateInfo(gate.outcome, gate.approval_id, gate.snapshot_id)

    async def ensure_a1(self, run_id: UUID, plan_id: UUID, *, actor_id: UUID) -> GateInfo:
        return await run_in_threadpool(self._ensure_a1, run_id, plan_id, actor_id)


    def _in_session(self, operation: Callable[..., T], **kwargs) -> T:
        with self._session_factory() as db:
            return operation(db, **kwargs)

    async def _build_screening_context(self, *, run_id: UUID, caller_id: UUID, candidate_id: UUID):
        return await run_in_threadpool(
            self._in_session, screening_service.build_agent_context,
            run_id=run_id, caller_id=caller_id, candidate_id=candidate_id,
            max_abstract_chars=self._settings.max_abstract_chars,
        )

    async def search(
        self, run_id: UUID, plan: PlanRef, iteration: int, *, actor_id: UUID,
    ) -> str:
        kwargs = dict(run_id=run_id, caller_id=actor_id, plan_id=plan.id, iteration=iteration)
        try:
            await run_in_threadpool(self._in_session, search_service.reap_interrupted, **kwargs)
            for _ in range(MAX_ATTEMPTS_PER_PAIR):
                progress = await run_in_threadpool(
                    self._in_session, search_service.get_search_progress, **kwargs,
                )
                if progress.in_flight:
                    return "busy"
                if not progress.pending:
                    break
                await run_in_threadpool(
                    self._in_session, search_service.execute_search,
                    run_id=run_id, caller_id=actor_id, iteration=iteration,
                    sources=self._search_sources, only=progress.pending, expected_plan_id=plan.id,
                )
            progress = await run_in_threadpool(
                self._in_session, search_service.get_search_progress, **kwargs,
            )
        except search_service.SearchBusyConflict:
            return "busy"
        except (ApprovalConflict, SearchConflict):
            return "blocked"
        if progress.in_flight:
            return "busy"
        if progress.status == SearchStatus.INCOMPLETE:
            return "blocked"
        return progress.status.value


    async def _screen_one(self, *, run_id: UUID, caller_id: UUID, candidate_id: UUID) -> None:
        kwargs = dict(run_id=run_id, caller_id=caller_id, candidate_id=candidate_id)
        context, marker = await self._build_screening_context(**kwargs)
        if not (context.abstract or "").strip():
            await run_in_threadpool(
                self._in_session, screening_service.record_agent_decision, **kwargs, marker=marker,
                proposal=ScreeningProposal(decision="uncertain", reason="abstract_missing"), source="rule",
            )
            return

        for _ in range(self._settings.screening_max_attempts):
            try:
                result = await self._screening_agent.propose(context.model_copy(deep=True))
                break
            except ProposalRejected:
                continue
            except (LLMTimeoutError, LLMSchemaError) as error:
                logger.info("Screening skipped candidate_id=%s error=%s", candidate_id, error.code)
                return
        else:
            logger.info("Screening skipped candidate_id=%s error=proposal_rejected", candidate_id)
            return

        await run_in_threadpool(
            self._in_session, screening_service.record_agent_decision, **kwargs, marker=marker,
            proposal=result.output, prompt_version=self._screening_agent.prompt_version,
            model=result.model, latency_ms=result.latency_ms,
        )

    async def screen_all(
        self, run_id: UUID, plan: PlanRef, iteration: int = 1, *, actor_id: UUID,
    ) -> str:
        kwargs = dict(run_id=run_id, caller_id=actor_id, plan_id=plan.id)
        try:
            if not await run_in_threadpool(self._in_session, screening_service.count_undecided, **kwargs):
                return "completed"
            total = await run_in_threadpool(self._in_session, screening_service.count_plan_candidates, **kwargs)
            if total > self._settings.screening_max_candidates:
                return "over_budget"

            candidates = await run_in_threadpool(self._in_session, screening_service.list_undecided, **kwargs)
            for candidate_id in candidates:
                try:
                    await self._screen_one(run_id=run_id, caller_id=actor_id, candidate_id=candidate_id)
                except StaleScreeningContext:
                    logger.info("Screening context changed candidate_id=%s", candidate_id)
                except LLMProviderError as error:
                    logger.info("Screening stopped error=%s", error.code)
                    return "failed"
            remaining = await run_in_threadpool(self._in_session, screening_service.count_undecided, **kwargs)
        except (ApprovalConflict, ScreeningConflict, screening_service.CandidateNotFound):
            return "blocked"
        return "failed" if remaining else "completed"


    async def read_all(
        self, run_id: UUID, plan: PlanRef, iteration: int, *, actor_id: UUID,
    ) -> ReadingOutcome:
        scope = dict(
            caller_id=actor_id, run_id=run_id, expected_plan_id=plan.id, expected_plan_version=plan.version,
        )
        candidate_id = None
        try:
            progress = await run_in_threadpool(
                reading_service.get_reading_progress, self._session_factory, **scope, iteration=iteration,
            )
            if progress.undecided_count:
                return ReadingOutcome("blocked", error_code="reading_screening_incomplete")
            if progress.pending:
                if self._reading_provider is None:
                    return ReadingOutcome("blocked", error_code="reading_provider_unavailable")
                if self._reading_agent is None:
                    return ReadingOutcome("blocked", error_code="reading_llm_unavailable")
                for item in progress.pending:
                    candidate_id = item.candidate_id
                    await reading_service.read_candidate_for_workflow(
                        self._session_factory, **scope, candidate_id=candidate_id,
                        expected_screening_decision_id=item.screening_decision_id,
                        provider=self._reading_provider, agent=self._reading_agent,
                    )

            candidate_id = None
            progress = await run_in_threadpool(
                reading_service.get_reading_progress, self._session_factory, **scope, iteration=iteration,
            )
            if progress.undecided_count or progress.pending:
                return ReadingOutcome("blocked", error_code="reading_inputs_changed")
        except ReadingBlocked as error:
            return ReadingOutcome("blocked", error_code=error.code)
        except (ApprovalConflict, SearchConflict, ScreeningConflict, ReadingConflict, CandidateNotFound, runs.RunNotFound):
            return ReadingOutcome("blocked", error_code="reading_conflict", error_candidate_id=candidate_id)
        except (FullTextError, LLMError) as error:
            return ReadingOutcome("failed", error_code=error.code, error_candidate_id=candidate_id)
        except ProposalRejected:
            return ReadingOutcome("failed", error_code="reading_proposal_rejected", error_candidate_id=candidate_id)
        except SQLAlchemyError:
            logger.exception("Reading database operation failed for run_id=%s", run_id)
            return ReadingOutcome("failed", error_code="reading_storage_error", error_candidate_id=candidate_id)

        return ReadingOutcome(
            "completed" if progress.results else "empty",
            result_ids=tuple(item.id for item in progress.results),
            evidence_ids=tuple(evidence_id for item in progress.results for evidence_id in item.evidence_ids),
            missing_candidate_ids=tuple(item.candidate_id for item in progress.results if item.status == "missing"),
        )


    async def assess_gaps(
        self, run_id: UUID, plan: PlanRef, iteration: int, *,
        actor_id: UUID, reading_result_ids: tuple[UUID, ...],
    ) -> GapOutcome:
        try:
            result = await run_in_threadpool(
                self._in_session, gap_service.assess_reading_results,
                caller_id=actor_id, run_id=run_id, expected_plan_id=plan.id,
                expected_plan_version=plan.version, search_iteration=iteration,
                expected_reading_result_ids=reading_result_ids,
                policy=GapPolicy(max_search_rounds=self._settings.gap_max_search_rounds),
            )
        except GapCheckConflict as error:
            logger.info("Gap Check blocked for run_id=%s: %s", run_id, error)
            return GapOutcome("blocked", error_code=str(error).split(":")[0])
        except (ApprovalConflict, SearchConflict, runs.RunNotFound):
            return GapOutcome("blocked", error_code="gap_conflict")
        except SQLAlchemyError:
            logger.exception("Gap Check database operation failed for run_id=%s", run_id)
            return GapOutcome("failed", error_code="gap_storage_error")
        return GapOutcome("completed", assessment=result)


    async def ensure_a2(
        self, run_id: UUID, plan: PlanRef, *, actor_id: UUID, expected_assessment_id: UUID,
    ) -> A2Outcome:
        try:
            result = await run_in_threadpool(
                self._in_session, approval.get_or_create_a2, run_id=run_id, actor_id=actor_id,
                expected_plan_id=plan.id, expected_plan_version=plan.version,
                expected_assessment_id=expected_assessment_id,
            )
        except (ApprovalConflict, SearchConflict, runs.RunNotFound) as error:
            code = str(error)
            if code not in ("gap_assessment_superseded", "gap_plan_changed", "gap_workflow_context_required"):
                code = "a2_stale"
            return A2Outcome(GateOutcome.STALE, error_code=code)
        except SQLAlchemyError:
            logger.error(
                "A2 storage error run_id=%s plan_id=%s plan_version=%s assessment_id=%s",
                run_id, plan.id, plan.version, expected_assessment_id,
            )
            return A2Outcome(GateOutcome.STALE, error_code="a2_storage_error", failed=True)
        return A2Outcome(result.outcome, result.approval_id, result.snapshot_id, result.decision_reason)

    async def synthesize(
        self, run_id: UUID, *, actor_id: UUID, expected_snapshot_id: UUID,
    ) -> FindingsOutcome:
        try:
            findings, _ = await run_in_threadpool(
                self._in_session, synthesis_service.create_findings, caller_id=actor_id, run_id=run_id,
                request=FindingsCreate(evidence_snapshot_id=expected_snapshot_id),
            )
        except SynthesisConflict:
            return FindingsOutcome(error_code="synthesis_findings_conflict")
        except (ApprovalConflict, SearchConflict, runs.RunNotFound):
            return FindingsOutcome(error_code="a2_stale")
        except SQLAlchemyError:
            logger.error("Synthesis storage error run_id=%s snapshot_id=%s", run_id, expected_snapshot_id)
            return FindingsOutcome(error_code="synthesis_storage_error", failed=True)
        return FindingsOutcome(finding_id=findings.id)

    async def write_report(
        self, run_id: UUID, *, actor_id: UUID, expected_assessment_id: UUID,
        expected_snapshot_id: UUID | None, finding_id: UUID | None, status: ReportStatus,
    ) -> ReportOutcome:
        try:
            report, _ = await run_in_threadpool(
                self._in_session, report_service.create_report, caller_id=actor_id, run_id=run_id,
                expected_assessment_id=expected_assessment_id, expected_snapshot_id=expected_snapshot_id,
                request=ReportCreate(status=status, finding_id=finding_id),
            )
        except ReportConflict as error:
            code = str(error)
            if not code.startswith(("report_", "gap_")):
                code = "report_conflict"
            return ReportOutcome(error_code=code)
        except (ApprovalConflict, SearchConflict, ScreeningConflict, runs.RunNotFound):
            return ReportOutcome(error_code="report_scope_changed")
        except SQLAlchemyError:
            logger.error(
                "Report storage error run_id=%s assessment_id=%s snapshot_id=%s finding_id=%s",
                run_id, expected_assessment_id, expected_snapshot_id, finding_id,
            )
            return ReportOutcome(error_code="report_storage_error", failed=True)
        return ReportOutcome(report.id, report.version, report.status)


DatabaseSteps = ServiceSteps

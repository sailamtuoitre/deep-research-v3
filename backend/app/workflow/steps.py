from collections.abc import Callable
from typing import Literal, TypeVar
from uuid import UUID

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.module_screening import service as screening_service
from app.module_Approval import service as approval
from app.module_Approval.domain import ApprovalConflict, GateOutcome, GateView
from app.module_planning.agent import PlanningAgent
from app.module_planning.service import PlanningService, create_initial_plan
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunRuleViolation, RunStatus

from app.module_search import service as search_service
from app.module_search.adapters.arxiv import ArxivSource
from app.module_search.adapters.europe_pmc import EuropePmcSource
from app.module_search.domain import MAX_ATTEMPTS_PER_PAIR, SearchConflict, SearchStatus
from app.module_search.ports import SearchSourcePort

from .nodes import GateInfo, PlanRef
from .state import RunStage, WorkflowState


T = TypeVar("T")


def derive_entry(
    status: RunStatus, *, has_plan: bool, a1_outcome: GateOutcome | None = None,
    search_status: SearchStatus | None = None,
) -> Literal["planning", "a1_gate", "search", "screening", "stop"]:
    if status == RunStatus.CREATED and not has_plan:
        return "planning"
    if has_plan and status in (RunStatus.PENDING_A1, RunStatus.PLAN_REVISION_REQUESTED):
        return "a1_gate"
    if has_plan and status in (RunStatus.READY_FOR_SEARCH, RunStatus.SEARCHING):
        if a1_outcome == GateOutcome.APPROVED:
            if search_status in (SearchStatus.COMPLETED, SearchStatus.PARTIAL):
                return "screening"
            return "search"
    return "stop"


class ServiceSteps:
    def __init__(
        self, session_factory: Callable[[], Session], *, agent: PlanningAgent | None = None,
        search_sources: dict[str, SearchSourcePort] | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings if settings is not None else get_settings()
        self._planning = PlanningService(session_factory)
        self._agent = agent
        self._search_sources = search_sources if search_sources is not None else {
            "europe_pmc": EuropePmcSource(), "arxiv": ArxivSource(),
        }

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
        iteration = 1
        if run.status in (RunStatus.READY_FOR_SEARCH, RunStatus.SEARCHING) and plan is not None:
            resolved = await run_in_threadpool(self._read_a1, run_id, actor_id)
            if resolved.plan_id == plan.id:
                gate = resolved
                if gate.outcome == GateOutcome.APPROVED:
                    progress = await run_in_threadpool(
                        self._call_search_service, search_service.get_search_progress,
                        run_id=run_id, caller_id=actor_id, plan_id=plan.id, iteration=iteration,
                    )
                    search_status = progress.status

        state = WorkflowState(
            run_id=run_id,
            iteration=iteration,
            entry=derive_entry(
                run.status, has_plan=plan is not None, a1_outcome=gate.outcome if gate else None,
                search_status=search_status,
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


    def _call_search_service(self, operation: Callable[..., T], **kwargs) -> T:
        with self._session_factory() as db:
            return operation(db, **kwargs)

    async def _build_screening_context(self, *, run_id: UUID, caller_id: UUID, candidate_id: UUID):
        return await run_in_threadpool(
            self._call_search_service, screening_service.build_agent_context,
            run_id=run_id, caller_id=caller_id, candidate_id=candidate_id,
            max_abstract_chars=self._settings.max_abstract_chars,
        )

    async def search(
        self, run_id: UUID, plan: PlanRef, iteration: int, *, actor_id: UUID,
    ) -> str:
        kwargs = dict(run_id=run_id, caller_id=actor_id, plan_id=plan.id, iteration=iteration)
        try:
            await run_in_threadpool(self._call_search_service, search_service.reap_interrupted, **kwargs)
            for _ in range(MAX_ATTEMPTS_PER_PAIR):
                progress = await run_in_threadpool(
                    self._call_search_service, search_service.get_search_progress, **kwargs,
                )
                if progress.in_flight:
                    return "busy"
                if not progress.pending:
                    break
                await run_in_threadpool(
                    self._call_search_service, search_service.execute_search,
                    run_id=run_id, caller_id=actor_id, iteration=iteration,
                    sources=self._search_sources, only=progress.pending, expected_plan_id=plan.id,
                )
            progress = await run_in_threadpool(
                self._call_search_service, search_service.get_search_progress, **kwargs,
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


DatabaseSteps = ServiceSteps

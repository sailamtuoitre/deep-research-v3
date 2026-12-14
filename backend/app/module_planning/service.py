from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.module_runs import service as runs
from app.module_runs.domain import Run, RunRuleViolation, plan_ready_for_a1

from . import repository
from .schemas import PlanResponse
from .agent import PlanningAgent, PlanningContext, PlanProposal
from .domain import MaterializedPlan, Plan, PlanCriterion, PlanView

SUPPORTED_SOURCES = ("europe_pmc", "arxiv")
MAX_PLANNING_QUERIES = 5


class PlanningLLMUnavailable(RuntimeError):
    """Backend has no LLM configured for planning."""


def materialize_plan(proposal: PlanProposal) -> MaterializedPlan:
    """C?p ID trong pham vi phien ban plan truocc khi ghi JSONB."""
    criteria: list[PlanCriterion] = [
        {"id": f"c{i}", "kind": "inclusion", "text": text}
        for i, text in enumerate(proposal.criteria.inclusion, start=1)
    ]
    criteria.extend(
        {"id": f"c{i}", "kind": "exclusion", "text": text}
        for i, text in enumerate(proposal.criteria.exclusion, start=len(criteria) + 1)
    )
    source_queries = ((source, text) for source in proposal.sources for text in proposal.queries)
    return {
        "subquestions": [
            {"id": f"sq{i}", "text": text}
            for i, text in enumerate(proposal.subquestions, start=1)
        ],
        "criteria": criteria,
        "queries": [
            {"id": f"q{i}", "source": source, "text": text}
            for i, (source, text) in enumerate(source_queries, start=1)
        ],
        "sources": list(proposal.sources),
    }


def _read_initial_plan(db: Session, caller_id: UUID, run_id: UUID) -> tuple[Run, Plan | None]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id)
        plan = repository.find_initial_plan(db, run_id=run.id)
        if plan is None:
            plan_ready_for_a1(run.status)
        return run, plan


def _save_initial_plan(
    db: Session, caller_id: UUID, snapshot: Run, draft: PlanProposal,
) -> tuple[Plan, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=snapshot.id, for_update=True)
        existing = repository.find_initial_plan(db, run_id=run.id)
        if existing is not None:
            return existing, False
        plan_ready_for_a1(run.status)
        if run.state_version != snapshot.state_version or run.question != snapshot.question:
            raise RunRuleViolation("Run đã thay đổi trong lúc tạo plan. Hãy gửi lại yêu cầu.")

        plan = repository.insert_initial_plan(
            db,
            run_id=run.id,
            **materialize_plan(draft),
        )
        runs.record_plan_ready(db, run=run, plan_version=plan.version)
        return plan, True


async def create_initial_plan(
    db: Session, *, caller_id: UUID, run_id: UUID, agent: PlanningAgent | None,
) -> tuple[Plan, bool]:
    """Tạo plan v1 và kiểm tra lại run trước khi ghi kết quả tạo từ LLM."""
    run, existing = await run_in_threadpool(_read_initial_plan, db, caller_id, run_id)
    if existing is not None:
        return existing, False

    if agent is None:
        raise PlanningLLMUnavailable

    context = PlanningContext(
        question=run.question,
        supported_sources=list(SUPPORTED_SOURCES),
        max_queries=MAX_PLANNING_QUERIES,
    )
    draft = (await agent.propose(context)).output

    return await run_in_threadpool(_save_initial_plan, db, caller_id, run, draft)


def list_plans(db: Session, *, caller_id: UUID, run_id: UUID) -> list[Plan]:
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id)
    return repository.list_plans(db, run_id=run.id)



class PlanNotFound(LookupError):
    pass


def _to_view(plan: Plan) -> PlanView:
    subquestions = [
        {"id": f"sq{i}", "text": item} if isinstance(item, str) else dict(item)
        for i, item in enumerate(plan.subquestions, start=1)
    ]
    if isinstance(plan.criteria, dict):
        legacy_criteria = (
            (kind, text)
            for kind in ("inclusion", "exclusion")
            for text in plan.criteria.get(kind, [])
        )
        criteria = [
            {"id": f"c{i}", "kind": kind, "text": text}
            for i, (kind, text) in enumerate(legacy_criteria, start=1)
        ]
    else:
        criteria = [dict(item) for item in plan.criteria]

    legacy_queries = (
        (source, item)
        for source in plan.sources
        for item in plan.queries
        if isinstance(item, str)
    )
    queries = [dict(item) for item in plan.queries if not isinstance(item, str)]
    queries.extend(
        {"id": f"q{i}", "source": source, "text": text}
        for i, (source, text) in enumerate(legacy_queries, start=1)
    )
    return PlanView(plan.id, plan.run_id, plan.version, subquestions, criteria, queries, list(plan.sources))


class PlanningService:
    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    async def get_current_plan(self, run_id: UUID, *, actor_id: UUID) -> PlanView | None:
        return await run_in_threadpool(self._get_current_plan, run_id, actor_id)

    def _get_current_plan(self, run_id: UUID, actor_id: UUID) -> PlanView | None:
        with self._session_factory() as db:
            runs.get_run(db, caller_id=actor_id, run_id=run_id)
            plan = repository.find_current_plan(db, run_id=run_id)
            return _to_view(plan) if plan is not None else None

    async def get_plan(self, plan_id: UUID, *, actor_id: UUID) -> PlanView:
        return await run_in_threadpool(self._get_plan, plan_id, actor_id)

    def _get_plan(self, plan_id: UUID, actor_id: UUID) -> PlanView:
        with self._session_factory() as db:
            plan = repository.find_plan(db, plan_id=plan_id)
            if plan is None:
                raise PlanNotFound(f"Plan {plan_id} not found.")
            try:
                runs.get_run(db, caller_id=actor_id, run_id=plan.run_id)
            except runs.RunNotFound:
                raise PlanNotFound(f"Plan {plan_id} not found.") from None
            return _to_view(plan)


def read_current_plan(db: Session, *, run_id: UUID) -> PlanResponse | None:
    """Read the stored plan shape in the caller's authorized transaction."""
    plan = repository.find_current_plan(db, run_id=run_id)
    return PlanResponse.model_validate(plan) if plan is not None else None

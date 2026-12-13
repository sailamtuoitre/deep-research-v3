from uuid import UUID

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.module_runs import service as runs
from app.module_runs.domain import Run, RunRuleViolation, plan_ready_for_a1

from . import repository
from .agent import PlanningAgent, PlanningContext, PlanProposal
from .domain import Plan

SUPPORTED_SOURCES = ("europe_pmc", "arxiv")
MAX_PLANNING_QUERIES = 5


class PlanningLLMUnavailable(RuntimeError):
    """Backend has no LLM configured for planning."""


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
            subquestions=draft.subquestions,
            criteria=draft.criteria.model_dump(exclude_unset=True),
            queries=draft.queries,
            sources=draft.sources,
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

from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.module_runs import service as runs

from . import repository
from .domain import Plan


class ResearchPlan(BaseModel):
    research_question: str
    objective: str
    scope: str
    inclusion_criteria: list[str]
    search_queries: list[str]


def generate_plan(research_question: str) -> ResearchPlan:
    """Tạo bản nháp kế hoạch từ câu hỏi nghiên cứu."""
    return ResearchPlan(
        research_question=research_question,
        objective=f"Tổng hợp bằng chứng để trả lời câu hỏi: {research_question}",
        scope="Các nghiên cứu trực tiếp liên quan đến câu hỏi nghiên cứu.",
        inclusion_criteria=[
            "Nghiên cứu trực tiếp đề cập đến chủ đề của câu hỏi.",
            "Tài liệu mô tả phương pháp và báo cáo kết quả có thể trích xuất.",
        ],
        search_queries=[research_question],
    )


def create_initial_plan(db: Session, *, caller_id: UUID, run_id: UUID) -> tuple[Plan, bool]:
    """Tạo plan v1 hoặc trả lại plan đã lưu khi request được gửi lại."""
    with db.begin():
        # Khóa run trước khi tìm plan v1 để hai request cùng run được xử lý tuần tự.
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        existing = repository.find_initial_plan(db, run_id=run.id)
        if existing is not None:
            return existing, False

        draft = generate_plan(run.question)
        plan = repository.insert_initial_plan(
            db,
            run_id=run.id,
            subquestions=[draft.research_question],
            criteria={
                "objective": draft.objective,
                "scope": draft.scope,
                "inclusion": draft.inclusion_criteria,
            },
            queries=draft.search_queries,
            sources=["europe_pmc", "arxiv"],
        )
        runs.record_plan_ready(db, run=run, plan_version=plan.version)
        return plan, True


def list_plans(db: Session, *, caller_id: UUID, run_id: UUID) -> list[Plan]:
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id)
    return repository.list_plans(db, run_id=run.id)

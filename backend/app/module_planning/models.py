from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

from .domain import PlanCriterion, PlanQuery, PlanSubquestion


class ResearchPlan(Base):
    __tablename__ = "research_plans"
    __table_args__ = (
        UniqueConstraint("run_id", "version", name="uq_research_plans_run_version"),
        CheckConstraint("version > 0", name="ck_research_plans_version"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id"))
    version: Mapped[int]
    subquestions: Mapped[list[PlanSubquestion] | list[str]] = mapped_column(JSONB)
    criteria: Mapped[list[PlanCriterion] | dict[str, Any]] = mapped_column(JSONB)
    queries: Mapped[list[PlanQuery] | list[str]] = mapped_column(JSONB)
    sources: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

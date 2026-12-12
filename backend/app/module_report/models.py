from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ResearchReport(Base):
    __tablename__ = "research_reports"
    __table_args__ = (
        UniqueConstraint("run_id", "version", name="uq_research_reports_run_version"),
        CheckConstraint("version > 0", name="ck_research_reports_version"),
        CheckConstraint(
            "(status = 'draft' AND finding_id IS NULL) OR "
            "(status = 'reviewed' AND finding_id IS NOT NULL)",
            name="ck_research_reports_status_finding",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id"))
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    finding_id: Mapped[UUID | None] = mapped_column(ForeignKey("research_findings.id"))
    version: Mapped[int]
    status: Mapped[str]
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    references: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    limitations: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

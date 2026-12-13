from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GapAssessment(Base):
    __tablename__ = "gap_assessments"
    __table_args__ = (
        UniqueConstraint("plan_id", "iteration"),
        CheckConstraint(
            "(search_iteration IS NULL AND input_fingerprint IS NULL AND workflow_context IS NULL) OR "
            "(search_iteration IS NOT NULL AND search_iteration > 0 AND input_fingerprint IS NOT NULL "
            "AND input_fingerprint ~ '^[0-9a-f]{64}$' AND workflow_context IS NOT NULL "
            "AND jsonb_typeof(workflow_context) = 'object')",
            name="ck_gap_workflow_context",
        ),
        Index("uq_gap_workflow_fingerprint", "plan_id", "search_iteration", "input_fingerprint",
              unique=True, postgresql_where=text("input_fingerprint IS NOT NULL")),
        CheckConstraint("iteration > 0", name="ck_gap_iteration"),
        CheckConstraint("coverage BETWEEN 0 AND 1", name="ck_gap_coverage"),
        CheckConstraint("budget_used >= 0", name="ck_gap_budget_used"),
        CheckConstraint(
            "next_action IN ('proceed', 'return_to_search', 'return_to_a1', 'create_draft')",
            name="ck_gap_next_action",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    iteration: Mapped[int]
    search_iteration: Mapped[int | None]
    input_fingerprint: Mapped[str | None] = mapped_column(Text)
    workflow_context: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    coverage: Mapped[float] = mapped_column(Float)
    missing_evidence: Mapped[list[str]] = mapped_column(JSONB)
    contradictions: Mapped[list[str]] = mapped_column(JSONB)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB)
    budget_used: Mapped[int]
    next_action: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

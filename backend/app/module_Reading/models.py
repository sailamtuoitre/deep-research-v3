from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ReadingResult(Base):
    __tablename__ = "reading_results"
    __table_args__ = (
        UniqueConstraint("run_id", "plan_id", "candidate_id", "screening_decision_id",
                         name="uq_reading_result_decision"),
        CheckConstraint("plan_version > 0", name="ck_reading_result_plan_version"),
        CheckConstraint(
            "(status = 'completed' AND missing_code IS NULL AND missing_reason IS NULL "
            "AND source_hash IS NOT NULL) OR "
            "(status = 'missing' AND missing_code IS NOT NULL AND missing_reason IS NOT NULL "
            "AND btrim(missing_reason) <> '' AND "
            "(missing_code = 'full_text_unavailable' OR "
            "(missing_code = 'no_matching_evidence' AND source_hash IS NOT NULL)))",
            name="ck_reading_result_outcome",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id"))
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    plan_version: Mapped[int]
    candidate_id: Mapped[UUID] = mapped_column(ForeignKey("run_candidates.id"))
    screening_decision_id: Mapped[UUID] = mapped_column(ForeignKey("screening_decisions.id"))
    status: Mapped[str] = mapped_column(Text)
    missing_code: Mapped[str | None] = mapped_column(Text)
    missing_reason: Mapped[str | None] = mapped_column(Text)
    source_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvidenceRecord(Base):
    __tablename__ = "evidence_records"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id"), index=True)
    candidate_id: Mapped[UUID] = mapped_column(ForeignKey("run_candidates.id"))
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    plan_version: Mapped[int]
    paper_id: Mapped[UUID] = mapped_column(ForeignKey("papers.id"))
    source_url: Mapped[str] = mapped_column(Text)
    source_version: Mapped[str | None] = mapped_column(Text)
    source_hash: Mapped[str] = mapped_column(Text)
    reading_result_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("reading_results.id", name="fk_evidence_reading_result"), index=True,
    )
    subquestion_ids: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    locator: Mapped[dict] = mapped_column(JSONB)
    excerpt: Mapped[str] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

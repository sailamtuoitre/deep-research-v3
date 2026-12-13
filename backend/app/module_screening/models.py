from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ScreeningDecision(Base):
    __tablename__ = "screening_decisions"
    __table_args__ = (
        UniqueConstraint("candidate_id", "version"),
        CheckConstraint("decision IN ('include', 'exclude', 'uncertain')", name="ck_screening_decision"),
        CheckConstraint(
            "(source IN ('manual', 'rule') AND prompt_version IS NULL AND model IS NULL) OR "
            "(source = 'agent' AND prompt_version IS NOT NULL AND model IS NOT NULL)",
            name="ck_screening_decision_provenance",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    candidate_id: Mapped[UUID] = mapped_column(ForeignKey("run_candidates.id"))
    version: Mapped[int]
    decision: Mapped[str] = mapped_column(Text)
    criterion_ids: Mapped[list[str]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(Text, server_default="manual")
    prompt_version: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

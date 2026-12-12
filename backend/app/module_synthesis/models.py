from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ResearchFindings(Base):
    __tablename__ = "research_findings"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id"), index=True)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    evidence_snapshot_id: Mapped[UUID] = mapped_column(
        ForeignKey("approval_snapshots.id"), unique=True,
    )
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

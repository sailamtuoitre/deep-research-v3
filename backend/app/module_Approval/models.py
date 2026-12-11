from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ApprovalSnapshot(Base):
    __tablename__ = "approval_snapshots"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    run_state_version: Mapped[int]
    plan_version: Mapped[int]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    content_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        Index("ix_approval_requests_run_id", "run_id"),
        Index(
            "uq_approval_requests_pending_gate", "run_id", "gate",
            unique=True, postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id"))
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("approval_snapshots.id"), unique=True)
    gate: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    snapshot: Mapped[ApprovalSnapshot] = relationship(lazy="joined")


class ApprovalDecision(Base):
    __tablename__ = "approval_decisions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    approval_request_id: Mapped[UUID] = mapped_column(ForeignKey("approval_requests.id"), unique=True)
    actor_id: Mapped[UUID]
    decision: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SearchAttempt(Base):
    __tablename__ = "search_attempts"
    __table_args__ = (UniqueConstraint("plan_id", "iteration", "source", "query", "attempt_no"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    iteration: Mapped[int]
    source: Mapped[str] = mapped_column(Text)
    query: Mapped[str] = mapped_column(Text)
    attempt_no: Mapped[int]
    status: Mapped[str] = mapped_column(Text)
    result_count: Mapped[int | None]
    error_code: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(),
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Paper(Base):
    __tablename__ = "papers"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    normalized_doi: Mapped[str | None] = mapped_column(Text, unique=True)
    pmids: Mapped[list[str]] = mapped_column(JSONB)
    europe_pmc_ids: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    arxiv_ids: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    title: Mapped[str] = mapped_column(Text)
    abstract: Mapped[str | None] = mapped_column(Text)
    authors: Mapped[list[str]] = mapped_column(JSONB)
    published_year: Mapped[int | None]


class RunCandidate(Base):
    __tablename__ = "run_candidates"
    __table_args__ = (UniqueConstraint("plan_id", "paper_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("research_plans.id"))
    paper_id: Mapped[UUID] = mapped_column(ForeignKey("papers.id"))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    provenance: Mapped[list[dict[str, str | None]]] = mapped_column(JSONB)
    paper: Mapped[Paper] = relationship(lazy="joined")

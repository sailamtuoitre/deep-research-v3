"""Add search attempts, papers and run candidates."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "2e51915b7ab3"
down_revision = "6b8e50eb6d24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "search_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("research_plans.id"), nullable=False),
        sa.Column("iteration", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("result_count", sa.Integer()),
        sa.Column("error_code", sa.Text()),
        sa.Column(
            "started_at", sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(), nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("plan_id", "iteration", "source", "query", "attempt_no"),
    )
    op.create_table(
        "papers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("normalized_doi", sa.Text(), unique=True),
        sa.Column("pmids", JSONB(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("authors", JSONB(), nullable=False),
        sa.Column("published_year", sa.Integer()),
    )
    op.create_table(
        "run_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("research_plans.id"), nullable=False),
        sa.Column("paper_id", sa.Uuid(), sa.ForeignKey("papers.id"), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.UniqueConstraint("plan_id", "paper_id"),
    )


def downgrade() -> None:
    op.drop_table("run_candidates")
    op.drop_table("papers")
    op.drop_table("search_attempts")

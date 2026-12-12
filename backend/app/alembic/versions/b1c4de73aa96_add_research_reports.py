"""Persist versioned research reports."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "b1c4de73aa96"
down_revision = "83f217c603ee"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("research_runs.id"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("research_plans.id"), nullable=False),
        sa.Column("finding_id", sa.Uuid(), sa.ForeignKey("research_findings.id")),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("content", JSONB(), nullable=False),
        sa.Column("references", JSONB(), nullable=False),
        sa.Column("limitations", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "version", name="uq_research_reports_run_version"),
        sa.CheckConstraint("version > 0", name="ck_research_reports_version"),
        sa.CheckConstraint(
            "(status = 'draft' AND finding_id IS NULL) OR "
            "(status = 'reviewed' AND finding_id IS NOT NULL)",
            name="ck_research_reports_status_finding",
        ),
    )


def downgrade() -> None:
    op.drop_table("research_reports")

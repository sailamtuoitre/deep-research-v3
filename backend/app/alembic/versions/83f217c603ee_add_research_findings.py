"""Persist findings derived from A2 evidence snapshots."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "83f217c603ee"
down_revision = "4e92a16c7bd3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_findings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("research_runs.id"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("research_plans.id"), nullable=False),
        sa.Column("evidence_snapshot_id", sa.Uuid(), sa.ForeignKey("approval_snapshots.id"),
                  nullable=False, unique=True),
        sa.Column("findings", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_research_findings_run_id", "research_findings", ["run_id"])


def downgrade() -> None:
    op.drop_table("research_findings")

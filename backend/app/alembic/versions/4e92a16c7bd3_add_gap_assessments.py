"""Persist Gap Check assessments and their handoff decisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "4e92a16c7bd3"
down_revision = "30dbf824c12a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gap_assessments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("research_plans.id"), nullable=False),
        sa.Column("iteration", sa.Integer(), nullable=False),
        sa.Column("coverage", sa.Float(), nullable=False),
        sa.Column("missing_evidence", JSONB(), nullable=False),
        sa.Column("contradictions", JSONB(), nullable=False),
        sa.Column("evidence_ids", JSONB(), nullable=False),
        sa.Column("budget_used", sa.Integer(), nullable=False),
        sa.Column("next_action", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("plan_id", "iteration"),
        sa.CheckConstraint("iteration > 0", name="ck_gap_iteration"),
        sa.CheckConstraint("coverage BETWEEN 0 AND 1", name="ck_gap_coverage"),
        sa.CheckConstraint("budget_used >= 0", name="ck_gap_budget_used"),
        sa.CheckConstraint(
            "next_action IN ('proceed', 'return_to_search', 'return_to_a1', 'create_draft')",
            name="ck_gap_next_action",
        ),
    )


def downgrade() -> None:
    op.drop_table("gap_assessments")

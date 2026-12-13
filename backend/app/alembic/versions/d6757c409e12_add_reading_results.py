from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "d6757c409e12"
down_revision = "c19b7904ce72"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("research_runs.id"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("research_plans.id"), nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), sa.ForeignKey("run_candidates.id"), nullable=False),
        sa.Column("screening_decision_id", sa.Uuid(), sa.ForeignKey("screening_decisions.id"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("missing_code", sa.Text()),
        sa.Column("missing_reason", sa.Text()),
        sa.Column("source_hash", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "plan_id", "candidate_id", "screening_decision_id",
                            name="uq_reading_result_decision"),
        sa.CheckConstraint("plan_version > 0", name="ck_reading_result_plan_version"),
        sa.CheckConstraint(
            "(status = 'completed' AND missing_code IS NULL AND missing_reason IS NULL "
            "AND source_hash IS NOT NULL) OR "
            "(status = 'missing' AND missing_code IS NOT NULL AND missing_reason IS NOT NULL "
            "AND btrim(missing_reason) <> '' AND "
            "(missing_code = 'full_text_unavailable' OR "
            "(missing_code = 'no_matching_evidence' AND source_hash IS NOT NULL)))",
            name="ck_reading_result_outcome",
        ),
    )
    op.add_column("evidence_records", sa.Column("reading_result_id", sa.Uuid()))
    op.add_column("evidence_records", sa.Column("subquestion_ids", JSONB(none_as_null=True)))
    op.create_foreign_key(
        "fk_evidence_reading_result", "evidence_records", "reading_results", ["reading_result_id"], ["id"],
    )
    op.create_index("ix_evidence_records_reading_result_id", "evidence_records", ["reading_result_id"])


def downgrade() -> None:
    op.drop_index("ix_evidence_records_reading_result_id", table_name="evidence_records")
    op.drop_constraint("fk_evidence_reading_result", "evidence_records", type_="foreignkey")
    op.drop_column("evidence_records", "subquestion_ids")
    op.drop_column("evidence_records", "reading_result_id")
    op.drop_table("reading_results")

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "6c392e18bc34"
down_revision = "d6757c409e12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("gap_assessments", sa.Column("search_iteration", sa.Integer()))
    op.add_column("gap_assessments", sa.Column("input_fingerprint", sa.Text()))
    op.add_column("gap_assessments", sa.Column("workflow_context", JSONB(none_as_null=True)))
    op.create_check_constraint(
        "ck_gap_workflow_context", "gap_assessments",
        "(search_iteration IS NULL AND input_fingerprint IS NULL AND workflow_context IS NULL) OR "
        "(search_iteration IS NOT NULL AND search_iteration > 0 AND input_fingerprint IS NOT NULL "
        "AND input_fingerprint ~ '^[0-9a-f]{64}$' AND workflow_context IS NOT NULL "
        "AND jsonb_typeof(workflow_context) = 'object')",
    )
    op.create_index(
        "uq_gap_workflow_fingerprint", "gap_assessments",
        ["plan_id", "search_iteration", "input_fingerprint"], unique=True,
        postgresql_where=sa.text("input_fingerprint IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_gap_workflow_fingerprint", table_name="gap_assessments")
    op.drop_constraint("ck_gap_workflow_context", "gap_assessments", type_="check")
    op.drop_column("gap_assessments", "workflow_context")
    op.drop_column("gap_assessments", "input_fingerprint")
    op.drop_column("gap_assessments", "search_iteration")

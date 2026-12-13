"""Add provenance to screening decisions."""

import sqlalchemy as sa
from alembic import op

revision = "f0b72d349c18"
down_revision = "b1c4de73aa96"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "screening_decisions",
        sa.Column("source", sa.Text(), nullable=False, server_default="manual"),
    )
    op.add_column("screening_decisions", sa.Column("prompt_version", sa.Text()))
    op.add_column("screening_decisions", sa.Column("model", sa.Text()))
    op.create_check_constraint(
        "ck_screening_decision_provenance", "screening_decisions",
        "(source = 'manual' AND prompt_version IS NULL AND model IS NULL) OR "
        "(source = 'agent' AND prompt_version IS NOT NULL AND model IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_screening_decision_provenance", "screening_decisions", type_="check")
    op.drop_column("screening_decisions", "model")
    op.drop_column("screening_decisions", "prompt_version")
    op.drop_column("screening_decisions", "source")

"""Store paper abstracts and permit rule-based screening decisions."""

import sqlalchemy as sa
from alembic import op


revision = "c19b7904ce72"
down_revision = "a61518d32a21"
branch_labels = None
depends_on = None

CONSTRAINT = "ck_screening_decision_provenance"
ORIGINAL = (
    "(source = 'manual' AND prompt_version IS NULL AND model IS NULL) OR "
    "(source = 'agent' AND prompt_version IS NOT NULL AND model IS NOT NULL)"
)
WITH_RULE = (
    "(source IN ('manual', 'rule') AND prompt_version IS NULL AND model IS NULL) OR "
    "(source = 'agent' AND prompt_version IS NOT NULL AND model IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column("papers", sa.Column("abstract", sa.Text(), nullable=True))
    op.drop_constraint(CONSTRAINT, "screening_decisions", type_="check")
    op.create_check_constraint(CONSTRAINT, "screening_decisions", WITH_RULE)


def downgrade() -> None:
    # Restoring the old constraint requires resolving rule rows before downgrading.
    op.drop_constraint(CONSTRAINT, "screening_decisions", type_="check")
    op.create_check_constraint(CONSTRAINT, "screening_decisions", ORIGINAL)
    op.drop_column("papers", "abstract")

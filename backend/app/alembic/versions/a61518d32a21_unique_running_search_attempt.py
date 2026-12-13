"""Allow one running Search attempt per plan, iteration and pair."""

import sqlalchemy as sa
from alembic import op


revision = "a61518d32a21"
down_revision = "f0b72d349c18"
branch_labels = None
depends_on = None

INDEX = "uq_search_attempt_running_pair"


def upgrade() -> None:
    op.create_index(
        INDEX, "search_attempts", ["plan_id", "iteration", "source", "query"],
        unique=True, postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="search_attempts")

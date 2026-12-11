"""Store arXiv source identifiers for search papers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "ca5723046ef1"
down_revision = "ffe37973d70a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("papers", sa.Column("arxiv_ids", JSONB(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("papers", "arxiv_ids")

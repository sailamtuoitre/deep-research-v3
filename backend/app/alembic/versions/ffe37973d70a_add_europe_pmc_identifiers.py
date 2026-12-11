"""Store Europe PMC source identifiers for search papers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "ffe37973d70a"
down_revision = "2e51915b7ab3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("papers", sa.Column("europe_pmc_ids", JSONB(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("papers", "europe_pmc_ids")

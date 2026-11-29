"""drop user_investment.apy (duplicates offer_variant.apy)

Revision ID: b7e4d2a9c1f3
Revises: 34c553d5ce23
Create Date: 2026-11-29 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e4d2a9c1f3"
down_revision: str | Sequence[str] | None = "34c553d5ce23"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(sa.text("ALTER TABLE user_investment DROP COLUMN apy;"))


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(sa.text("ALTER TABLE user_investment ADD COLUMN apy DECIMAL(20, 16);"))

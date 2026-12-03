"""Adds a short-lived activation record for the initial administrator."""

import sqlalchemy as sa
from alembic import op

revision = "0004_admin_activation"
down_revision = "0003_mcp_oauth"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_activation",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("browser", sa.Boolean(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_single_activation"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade():
    op.drop_table("admin_activation")

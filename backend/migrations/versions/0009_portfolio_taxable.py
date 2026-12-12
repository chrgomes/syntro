"""Mark tracked portfolios as taxable (non-registered) or registered, for the capital gains report.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("portfolios", sa.Column("taxable", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("portfolios", "taxable")

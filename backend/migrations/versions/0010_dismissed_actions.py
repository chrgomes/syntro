"""Dividends and splits from the market data that the admin chose not to add to a portfolio.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dismissed_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ticker", sa.String(15), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("portfolio_id", "ticker", "kind", "day", name="uq_dismissed_action"),
    )
    op.create_index("ix_dismissed_actions_portfolio_id", "dismissed_actions", ["portfolio_id"])


def downgrade() -> None:
    op.drop_index("ix_dismissed_actions_portfolio_id", table_name="dismissed_actions")
    op.drop_table("dismissed_actions")

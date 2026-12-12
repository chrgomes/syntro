"""Account types and contribution room, and target allocations for rebalancing.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("portfolios", sa.Column("account_type", sa.String(10), nullable=False, server_default="taxable"))
    op.add_column("portfolios", sa.Column("rebalance_band", sa.Float(), nullable=False, server_default="0.05"))
    # registered accounts marked before types existed: "other registered" until a type is chosen
    op.execute("UPDATE portfolios SET account_type = 'registered' WHERE taxable = false")
    op.create_table(
        "portfolio_targets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ticker", sa.String(15), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.UniqueConstraint("portfolio_id", "ticker", name="uq_portfolio_target"),
    )
    op.create_index("ix_portfolio_targets_portfolio_id", "portfolio_targets", ["portfolio_id"])
    op.create_table(
        "contribution_room",
        sa.Column("account_type", sa.String(10), primary_key=True),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("lifetime", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("contribution_room")
    op.drop_index("ix_portfolio_targets_portfolio_id", table_name="portfolio_targets")
    op.drop_table("portfolio_targets")
    op.drop_column("portfolios", "rebalance_band")
    op.drop_column("portfolios", "account_type")

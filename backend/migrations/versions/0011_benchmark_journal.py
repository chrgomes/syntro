"""A benchmark per portfolio, and the trade journal: notes on trades, and on paper orders until they fill.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("portfolios", sa.Column("benchmark", sa.String(15), nullable=True))
    op.add_column("paper_orders", sa.Column("journal", sa.JSON(), nullable=True))
    op.create_table(
        "trade_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("transaction_id", sa.Integer(),
                  sa.ForeignKey("portfolio_transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("setup", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("stop", sa.Float(), nullable=True),
        sa.Column("target", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Integer(), nullable=True),
        sa.Column("lesson", sa.Text(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("transaction_id"),
    )


def downgrade() -> None:
    op.drop_table("trade_notes")
    op.drop_column("paper_orders", "journal")
    op.drop_column("portfolios", "benchmark")

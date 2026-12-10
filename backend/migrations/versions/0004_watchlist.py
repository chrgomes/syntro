"""Watchlist: the stocks shown on the market dashboard.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "watchlist_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticker", sa.String(15), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("added_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("ticker"),
    )


def downgrade() -> None:
    op.drop_table("watchlist_items")

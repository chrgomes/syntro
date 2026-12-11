"""Opportunity scores: the admin's weights, and a permanent daily snapshot per stock.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "score_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("weights", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "score_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticker", sa.String(15), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("factors", sa.JSON(), nullable=False),
        sa.Column("weights", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("ticker", "day", name="uq_score_snapshots_ticker_day"),
    )
    op.create_index("ix_score_snapshots_ticker", "score_snapshots", ["ticker"])
    op.create_index("ix_score_snapshots_day", "score_snapshots", ["day"])


def downgrade() -> None:
    op.drop_index("ix_score_snapshots_day", table_name="score_snapshots")
    op.drop_index("ix_score_snapshots_ticker", table_name="score_snapshots")
    op.drop_table("score_snapshots")
    op.drop_table("score_settings")

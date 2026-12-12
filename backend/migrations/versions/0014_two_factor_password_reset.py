"""Two-factor sign-in, sign out everywhere, and password reset links.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("admin_users") as t:
        t.add_column(sa.Column("totp_secret", sa.String(255), nullable=True))
        t.add_column(sa.Column("totp_pending", sa.String(255), nullable=True))
        t.add_column(sa.Column("totp_last_step", sa.BigInteger(), nullable=True))
        t.add_column(sa.Column("recovery_codes", sa.JSON(), nullable=True))
        t.add_column(sa.Column("session_version", sa.Integer(), nullable=False, server_default="1"))
        t.add_column(sa.Column("password_changed_at", sa.DateTime(), nullable=True))
    op.create_table(
        "password_resets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_password_resets_user_id", "password_resets", ["user_id"])


def downgrade() -> None:
    op.drop_table("password_resets")          # takes its index with it (MySQL won't drop one a foreign key uses)
    with op.batch_alter_table("admin_users") as t:
        for c in ("password_changed_at", "session_version", "recovery_codes", "totp_last_step", "totp_pending", "totp_secret"):
            t.drop_column(c)

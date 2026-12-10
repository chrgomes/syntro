"""Model versions, and archive instead of delete for prediction runs.

Creates model_versions, records the engine as it stood before this change as
next-day 1.0.0, and links every existing run to it (they were all made by that engine).
Adds prediction_runs.archived_at.

The settings below are a frozen copy of app.predictor.engine.settings() for 1.0.0:
never edit them. A later model change gets a new version, created when first used.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10
"""
import hashlib
import json
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

BASELINE_SETTINGS = {
    "factorKeepThreshold": 0.001,
    "holdoutFraction": 0.2,
    "minRows": 300,
    "models": {
        "Gradient boosting": {"learning_rate": 0.03, "max_depth": 3, "n_estimators": 200, "random_state": 0,
                              "subsample": 0.8},
        "Ridge regression": {"alpha": 10.0, "standardize": True},
    },
    "rangeZ": 1.96,
    "target": "next-day return",
    "walkForwardSplits": 5,
}
BASELINE_DESCRIPTION = (
    "Ridge regression and gradient boosting on price, volume, market, candlestick, earnings and sentiment "
    "features, walk-forward tested against a no-change baseline."
)


def _fingerprint(settings: dict) -> str:
    # Same as app.predictor.adapter.fingerprint
    return hashlib.sha256(json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def upgrade() -> None:
    versions = op.create_table(
        "model_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("name", "version", name="uq_model_versions_name_version"),
    )
    op.bulk_insert(versions, [{
        "name": "next-day", "version": "1.0.0", "description": BASELINE_DESCRIPTION,
        "settings": BASELINE_SETTINGS, "fingerprint": _fingerprint(BASELINE_SETTINGS),
        "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }])
    conn = op.get_bind()
    baseline_id = conn.execute(sa.text(
        "SELECT id FROM model_versions WHERE name = 'next-day' AND version = '1.0.0'")).scalar_one()

    with op.batch_alter_table("prediction_runs") as batch:
        batch.add_column(sa.Column("model_version_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("archived_at", sa.DateTime(), nullable=True))

    conn.execute(sa.text("UPDATE prediction_runs SET model_version_id = :id"), {"id": baseline_id})

    with op.batch_alter_table("prediction_runs") as batch:
        batch.alter_column("model_version_id", existing_type=sa.Integer(), nullable=False)
        batch.create_foreign_key("fk_prediction_runs_model_version_id", "model_versions",
                                 ["model_version_id"], ["id"])
        batch.create_index("ix_prediction_runs_model_version_id", ["model_version_id"])
        batch.create_index("ix_prediction_runs_archived_at", ["archived_at"])


def downgrade() -> None:
    # Foreign key first: MySQL won't drop an index a foreign key still uses.
    with op.batch_alter_table("prediction_runs") as batch:
        batch.drop_constraint("fk_prediction_runs_model_version_id", type_="foreignkey")
        batch.drop_index("ix_prediction_runs_model_version_id")
        batch.drop_index("ix_prediction_runs_archived_at")
        batch.drop_column("archived_at")
        batch.drop_column("model_version_id")
    op.drop_table("model_versions")

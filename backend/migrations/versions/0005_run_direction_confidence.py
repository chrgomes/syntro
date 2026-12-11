"""Direction and confidence on each saved forecast, for the Prediction Performance Lab.

direction   up | down | flat: where the forecast says the price goes from the last close
confidence  the chance (0.5 to 1) that the called direction is right, read off the forecast's
            own 95% range: a normal spread centred on the forecast price, with
            sd = (high - low) / (2 * rangeZ), rangeZ from the run's model version settings

Existing runs are filled in here with the same rule as app.predictor.service, copied below so
this migration keeps working if that code changes.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11
"""
import json
import math

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

DEFAULT_RANGE_Z = 1.96


def _direction_confidence(last_close, forecast, low, high, z):
    move = forecast - last_close
    direction = "up" if move > 0 else "down" if move < 0 else "flat"
    sd = (high - low) / (2 * z) if z else 0
    if direction == "flat" or sd <= 0:
        return direction, 0.5
    p = 0.5 * (1 + math.erf(abs(move) / sd / math.sqrt(2)))
    return direction, p


def upgrade() -> None:
    with op.batch_alter_table("prediction_runs") as batch:
        batch.add_column(sa.Column("direction", sa.String(5), nullable=True))
        batch.add_column(sa.Column("confidence", sa.Float(), nullable=True))

    conn = op.get_bind()
    versions = sa.table("model_versions", sa.column("id", sa.Integer), sa.column("settings", sa.JSON))
    z_by_version = {}
    for vid, settings in conn.execute(sa.select(versions.c.id, versions.c.settings)):
        if isinstance(settings, str):
            settings = json.loads(settings)
        z_by_version[vid] = float((settings or {}).get("rangeZ") or DEFAULT_RANGE_Z)

    rows = conn.execute(sa.text(
        "SELECT id, model_version_id, last_close, forecast_price, forecast_low, forecast_high "
        "FROM prediction_runs")).all()
    for rid, vid, last, price, low, high in rows:
        direction, confidence = _direction_confidence(last, price, low, high,
                                                      z_by_version.get(vid, DEFAULT_RANGE_Z))
        conn.execute(sa.text("UPDATE prediction_runs SET direction = :d, confidence = :c WHERE id = :id"),
                     {"d": direction, "c": confidence, "id": rid})

    with op.batch_alter_table("prediction_runs") as batch:
        batch.alter_column("direction", existing_type=sa.String(5), nullable=False)
        batch.alter_column("confidence", existing_type=sa.Float(), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("prediction_runs") as batch:
        batch.drop_column("confidence")
        batch.drop_column("direction")

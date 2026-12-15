"""The Alembic migrations must build exactly the schema the models describe.

If this fails after a model change, generate a migration:
    alembic revision --autogenerate -m "describe the change"
then review it and run the tests again.
"""
import os

import pytest

alembic = pytest.importorskip("alembic")

from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from app.db import Base  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_migrations_match_models(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    cfg = Config(os.path.join(BACKEND, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND, "migrations"))
    monkeypatch.setattr("app.config.settings", type("S", (), {"database_url": url, "migration_database_url": ""})())
    command.upgrade(cfg, "head")

    engine = create_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    engine.dispose()
    assert diff == [], f"models and migrations differ: {diff}"


def test_downgrade_then_upgrade(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'roundtrip.db'}"
    cfg = Config(os.path.join(BACKEND, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND, "migrations"))
    monkeypatch.setattr("app.config.settings", type("S", (), {"database_url": url, "migration_database_url": ""})())
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_0003_links_existing_runs_to_the_baseline_version(tmp_path, monkeypatch):
    """Runs saved before model versions existed get next-day 1.0.0, matching the code's fingerprint."""
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from app.predictor.adapter import NextDayPredictor, ensure_version

    url = f"sqlite:///{tmp_path / 'backfill.db'}"
    cfg = Config(os.path.join(BACKEND, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND, "migrations"))
    monkeypatch.setattr("app.config.settings", type("S", (), {"database_url": url, "migration_database_url": ""})())
    command.upgrade(cfg, "0002")

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO prediction_runs (created_at, source, ticker, label, last_date, next_date, last_close, "
            "model, forecast_price, forecast_low, forecast_high, verdict, holdout_confirmed, review_status, "
            "notes, result) VALUES ('2026-12-01 10:00:00', 'live', 'AAPL', 'AAPL', '2026-11-30', '2026-12-01', "
            "100, 'Ridge regression', 101, 98, 104, 'bad', 0, 'pending', '', '{}')"))
    command.upgrade(cfg, "head")

    with Session(engine) as db:
        version_id, archived, direction, confidence = db.execute(text(
            "SELECT model_version_id, archived_at, direction, confidence FROM prediction_runs")).one()
        # 0005: forecast 101 from 100 with a 98-104 range: sd = 6 / (2 * 1.96), P(up) = Phi(1 / sd)
        assert direction == "up" and abs(confidence - 0.7432) < 1e-3
        baseline = ensure_version(db, NextDayPredictor())   # raises if the frozen settings drifted
        assert (baseline.id, baseline.version) == (version_id, "1.0.0") and archived is None
    engine.dispose()

"""Opportunity scores: factor scaling, weights, the forecast factor and daily snapshots."""
import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.db import SessionLocal  # noqa: E402
from app.marketdata import FakeProvider, MarketDataService, set_provider  # noqa: E402
from app.models import ScoreSnapshot  # noqa: E402
from app.predictor import batch  # noqa: E402
from app.research import scoring  # noqa: E402

BASE = "/api/admin/market"


@pytest.fixture(autouse=True)
def fake_market():
    set_provider(FakeProvider())
    yield
    set_provider(None)


def _save(frames: dict[str, pd.Series]):
    with SessionLocal() as db:
        md = MarketDataService(db, FakeProvider({t: s.to_frame("Close") for t, s in frames.items()}))
        for t in frames:
            md.history(t, "5y")


def _steady(daily: float, days: int = 400, noise: float = 0.004, seed: int = 1) -> pd.Series:
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days, name="Date")
    r = daily + np.random.default_rng(seed).normal(0, noise, days)
    return pd.Series(100 * np.exp(np.cumsum(r)), index=idx)


def test_scale_and_band():
    assert scoring.scale(0, -0.15, 0.15) == 50
    assert scoring.scale(1, -0.15, 0.15) == 100 and scoring.scale(-1, -0.15, 0.15) == 0
    assert scoring.scale(0.15, 0.60, 0.15) == 100          # lower is better
    assert scoring.band(70) == "strong" and scoring.band(69.9) == "mixed"
    assert scoring.band(39.9) == "weak" and scoring.band(None) is None


def test_rising_calm_stock_beats_falling_wild_one(fresh_db):
    _save({"UPP": _steady(0.0012), "DWN": _steady(-0.0015, noise=0.03, seed=2)})
    with SessionLocal() as db:
        res = scoring.compute(db, ["UPP", "DWN", "NONE"])
    rows = {r["ticker"]: r for r in res["scores"]}
    assert rows["UPP"]["score"] > 70 and rows["UPP"]["band"] == "strong"
    assert rows["DWN"]["score"] < 40 and rows["DWN"]["band"] == "weak"
    assert rows["NONE"]["score"] is None and rows["NONE"]["factorsCounted"] == 0
    up = rows["UPP"]
    assert up["factorsCounted"] == 5                         # no forecast yet
    assert sum(f["points"] for f in up["factors"] if f["points"]) == pytest.approx(up["score"])
    fc = next(f for f in up["factors"] if f["key"] == "forecast")
    assert fc["weight"] == 0 and fc["value"] is None
    assert not res["forecastFactor"]["on"] and "scored forecasts" in res["forecastFactor"]["reason"]


def test_weights_are_saved_and_renormalized(fresh_db):
    _save({"UPP": _steady(0.0012)})
    with SessionLocal() as db:
        assert scoring.get_weights(db) == scoring.DEFAULT_WEIGHTS
        scoring.set_weights(db, {"trend": 1, "momentum": 1, "calm": 1, "quality": 0, "resilience": 0})
        res = scoring.compute(db, ["UPP"])
    row = res["scores"][0]
    by = {f["key"]: f for f in row["factors"]}
    assert row["factorsCounted"] == 3
    assert row["score"] == pytest.approx((by["trend"]["score"] + by["momentum"]["score"] + by["calm"]["score"]) / 3)


def test_short_history_has_too_few_factors(fresh_db):
    _save({"NEW": _steady(0.001, days=40)})
    with SessionLocal() as db:
        row = scoring.compute(db, ["NEW"])["scores"][0]
    assert row["factorsCounted"] < scoring.MIN_FACTORS and row["score"] is None and row["band"] is None


def test_forecast_factor_counts_only_with_a_lab_edge(fresh_db, monkeypatch):
    snap, _ = batch.start(["AAA"], None, background=False)
    assert snap["items"][0]["status"] == "saved", snap
    with SessionLocal() as db:
        off = scoring.compute(db, ["AAA"])["scores"][0]
        assert off["forecast"] and off["forecast"]["direction"] in ("up", "down", "flat")
        assert next(f for f in off["factors"] if f["key"] == "forecast")["weight"] == 0

        real = scoring.forecast_edge
        monkeypatch.setattr(scoring, "forecast_edge", lambda d: {**real(d), "on": True, "reason": "on"})
        on = scoring.compute(db, ["AAA"])["scores"][0]
    fc = next(f for f in on["factors"] if f["key"] == "forecast")
    assert fc["weight"] == scoring.DEFAULT_WEIGHTS["forecast"] and fc["score"] is not None
    assert on["factorsCounted"] == off["factorsCounted"] + 1


def test_endpoints_snapshot_once_per_day(client):
    h = admin_headers(client)
    assert client.get(f"{BASE}/scores").status_code == 401
    assert client.post(f"{BASE}/watchlist", json={"ticker": "AAA"}, headers=h).status_code == 201
    client.post(f"{BASE}/refresh", headers=h)

    first = client.get(f"{BASE}/scores", headers=h).json()
    tickers = [r["ticker"] for r in first["scores"]]
    assert tickers[0] == "AAA" and not first["scores"][0]["benchmark"]
    assert all(r["benchmark"] for r in first["scores"][1:])
    assert first["snapshotsAdded"] == sum(1 for r in first["scores"] if r["score"] is not None) > 0
    assert client.get(f"{BASE}/scores", headers=h).json()["snapshotsAdded"] == 0

    bad = client.put(f"{BASE}/scores/weights", json={"weights": {"luck": 5}}, headers=h)
    assert bad.status_code == 422
    assert client.put(f"{BASE}/scores/weights", json={"weights": {"trend": 101}}, headers=h).status_code == 422
    zero = {k: 0 for k in scoring.FACTOR_KEYS if k != "forecast"}
    assert client.put(f"{BASE}/scores/weights", json={"weights": zero}, headers=h).status_code == 422
    ok = client.put(f"{BASE}/scores/weights", json={"weights": {"trend": 50}}, headers=h)
    assert ok.status_code == 200 and ok.json()["weights"]["trend"] == 50
    with SessionLocal() as db:
        snaps = db.query(ScoreSnapshot).all()
    assert len(snaps) == first["snapshotsAdded"]            # weights change doesn't add a second snapshot
    assert snaps[0].weights["trend"] == scoring.DEFAULT_WEIGHTS["trend"]

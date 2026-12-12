"""Backtest of the Predictor's forecasts as a trading rule."""
import time
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.predictor import backtest as bt  # noqa: E402
from app.predictor.engine import synthetic_data  # noqa: E402


@pytest.fixture(scope="module")
def data():
    return synthetic_data(days=1800)


def test_no_look_ahead(data, monkeypatch):
    """Every fit sees only rows before the first row it forecasts."""
    stock, market = data
    labelled, cols = bt._features(stock, market)
    seen = []

    class Spy:
        def fit(self, X, y):
            self.n = len(X)

        def predict(self, X):
            seen.append(self.n)
            return np.zeros(len(X))

    monkeypatch.setattr(bt, "make_models", lambda names=None: {n: Spy() for n in names})
    rules = bt.Rules(years=1, refit=21)
    start = len(labelled) - bt.TRADING_DAYS
    bt.predictions(labelled, cols, start, rules)
    assert seen == list(range(start, len(labelled), 21))       # each fit ends right before its block
    assert len(seen) == bt.fits_needed(len(labelled), rules)


def test_positions_costs_and_cash():
    pred = np.array([0.002, 0.0005, -0.002, 0.003])
    assert list(bt.positions(pred, 0.001, short=False)) == [1, 0, 0, 1]
    assert list(bt.positions(pred, 0.001, short=True)) == [1, 0, -1, 1]
    pos = np.array([1.0, 1.0, 0.0, -1.0])
    ret = np.array([0.01, -0.02, 0.03, -0.01])
    rules = bt.Rules(cost_bps=10, cash_rate=0.0252)
    r = bt.daily_returns(pos, ret, rules)
    assert r == pytest.approx([0.01 - 0.001, -0.02, 0.0001 - 0.001, 0.01 - 0.001])


def test_luck_test_tells_foresight_from_chance():
    rng = np.random.default_rng(1)
    ret = rng.normal(0, 0.01, 500)
    assert bt.luck((ret > 0).astype(float), ret)["betterThanLuck"]          # knowing tomorrow
    assert not bt.luck(rng.integers(0, 2, 500).astype(float), ret)["betterThanLuck"]


def test_run_on_synthetic_prices(data):
    stock, market = data
    r = bt.run(stock, market, bt.Rules(years=2, cost_bps=5))
    assert r["days"] == 2 * bt.TRADING_DAYS and r["trainRows"] >= bt.MIN_TRAIN
    assert sum(y["days"] for y in r["yearly"]) == r["days"]
    growth = np.prod([1 + y["strategy"] for y in r["yearly"]])
    assert r["curve"][-1]["strategy"] == pytest.approx(growth)
    assert r["strategy"]["totalReturn"] == pytest.approx(growth - 1)
    assert 0 <= r["strategy"]["exposure"] <= 1 and r["strategy"]["shortShare"] == 0
    assert r["verdict"]["tone"] in ("good", "warn", "bad")
    assert len(r["curve"]) <= bt.MAX_POINTS + 1 and r["curve"][0]["date"] == r["start"]

    held = bt.run(stock, market, bt.Rules(years=2, threshold=-1.0, cost_bps=0))     # always in
    assert held["strategy"]["totalReturn"] == pytest.approx(held["hold"]["totalReturn"])
    assert held["strategy"]["trades"] == 1


def test_needs_two_years_to_learn_from(data):
    stock, market = data
    with pytest.raises(ValueError, match="Not enough history"):
        bt.run(stock, market, bt.Rules(years=6))


def test_saved_forecasts_as_trades():
    run = lambda d, last, actual: SimpleNamespace(actual_close=actual, last_close=last, direction=d,  # noqa: E731
                                                  next_date=date(2026, 3, 1), ticker="AAA")
    s = bt.saved_runs([run("up", 100, 102), run("down", 100, 97), run("up", 100, 99), run("up", 100, None)])
    assert s["forecasts"] == 3 and s["taken"] == 2
    assert s["strategy"] == pytest.approx((0.02 + 0 - 0.01) / 3)
    assert s["hold"] == pytest.approx((0.02 - 0.03 - 0.01) / 3)
    assert bt.saved_runs([]) is None


def test_backtest_api_runs_in_the_background(client):
    set_provider(FakeProvider())
    try:
        h = admin_headers(client)
        assert client.get("/api/admin/predictor/backtest", headers=h).json() is None
        body = {"ticker": "aaa", "market": "SPY", "years": 2, "threshold_pct": 0.05, "cost_bps": 5}
        r = client.post("/api/admin/predictor/backtest", json=body, headers=h)
        assert r.status_code == 202 and r.json()["ticker"] == "AAA"
        for _ in range(300):
            job = client.get("/api/admin/predictor/backtest", headers=h).json()
            if not job["running"]:
                break
            time.sleep(0.1)
        assert job["error"] == "" and job["result"]["ticker"] == "AAA" and job["result"]["saved"] is None
        assert job["result"]["rules"]["threshold"] == pytest.approx(0.0005)
        assert client.post("/api/admin/predictor/backtest", json={**body, "market": "aaa"}, headers=h).status_code == 400
    finally:
        set_provider(None)

"""Technical indicators: formulas, readings and the endpoint."""
import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.research import indicators as ind  # noqa: E402

BASE = "/api/admin/market"


@pytest.fixture(autouse=True)
def fake_market():
    set_provider(FakeProvider())
    yield
    set_provider(None)


def _frame(close, spread=1.0) -> pd.DataFrame:
    close = pd.Series(close, dtype=float, index=pd.bdate_range("2024-01-01", periods=len(close)))
    return pd.DataFrame({"Open": close, "High": close + spread / 2, "Low": close - spread / 2, "Close": close})


def test_moving_averages_and_bollinger():
    out = ind.compute(_frame(np.arange(1, 251)))
    assert out["sma20"].iloc[-1] == pytest.approx(np.mean(np.arange(231, 251)))
    assert out["sma200"].iloc[198] != out["sma200"].iloc[198] and out["sma200"].iloc[199] == pytest.approx(100.5)
    std = np.sqrt((20 ** 2 - 1) / 12)                       # population sd of 20 consecutive integers
    assert out["bb_upper"].iloc[-1] - out["sma20"].iloc[-1] == pytest.approx(2 * std)
    assert out["sma20"].iloc[-1] - out["bb_lower"].iloc[-1] == pytest.approx(2 * std)


def test_rsi():
    assert ind.rsi(pd.Series(np.arange(30, dtype=float))).iloc[-1] == 100       # only gains
    alt = pd.Series([10 + (i % 2) for i in range(40)], dtype=float)
    r = ind.rsi(alt)
    assert r.iloc[:14].isna().all() and r.iloc[14] == pytest.approx(50)       # equal gains and losses
    # independent Wilder loop
    c = pd.Series(np.random.default_rng(3).normal(0, 1, 120).cumsum() + 100)
    d = c.diff().dropna().to_numpy()
    g, lo = d[:14].clip(min=0).mean(), (-d[:14]).clip(min=0).mean()
    for x in d[14:]:
        g, lo = (g * 13 + max(x, 0)) / 14, (lo * 13 + max(-x, 0)) / 14
    assert ind.rsi(c).iloc[-1] == pytest.approx(100 - 100 / (1 + g / lo))


def test_macd_and_atr():
    flat = ind.compute(_frame([50.0] * 80, spread=2.0))
    assert flat["macd"].iloc[24] != flat["macd"].iloc[24] and flat["macd"].iloc[25] == 0
    assert flat["macd_signal"].iloc[32] != flat["macd_signal"].iloc[32] and flat["macd_signal"].iloc[33] == 0
    assert flat["atr"].iloc[12] != flat["atr"].iloc[12] and flat["atr"].iloc[-1] == pytest.approx(2.0)
    rising = ind.compute(_frame(np.linspace(10, 60, 120)))
    assert rising["macd"].iloc[-1] > 0
    assert rising["macd_hist"].iloc[-1] == pytest.approx(rising["macd"].iloc[-1] - rising["macd_signal"].iloc[-1])
    gap = _frame([10, 10, 20, 20] + [20] * 20, spread=1.0)  # a gap up counts in the true range
    tr = ind.atr(gap["High"], gap["Low"], gap["Close"], 3)
    assert tr.iloc[2] == pytest.approx((1 + 1 + 10.5) / 3)


def test_days_since_cross():
    a = pd.Series([1, 1, 1, 1, 1, 3, 3, 3], dtype=float)
    b = pd.Series([2] * 8, dtype=float)
    assert ind._days_since_cross(a, b) == (2, "above")
    assert ind._days_since_cross(b, a) == (2, "below")
    assert ind._days_since_cross(pd.Series([3.0] * 8), b) is None


def test_readings():
    up = _frame(100 * np.exp(np.linspace(0, 0.6, 300)))
    r = {x["key"]: x for x in ind.readings(up, ind.compute(up))}
    assert set(r) == {"trend", "rsi", "macd", "bollinger", "atr"}
    assert r["trend"]["tone"] == "up" and "uptrend" in r["trend"]["text"]
    assert r["rsi"]["value"] == 100 and "Overbought" in r["rsi"]["text"]
    short = _frame(np.linspace(10, 20, 80))
    keys = [x["key"] for x in ind.readings(short, ind.compute(short))]
    assert "trend" in keys and "200-day needs" in ind.readings(short, ind.compute(short))[0]["text"]


def test_endpoint(client):
    h = admin_headers(client)
    assert client.get(f"{BASE}/indicators/AAA").status_code == 401
    assert client.get(f"{BASE}/indicators/AAA?period=5y", headers=h).status_code == 400
    assert client.get(f"{BASE}/indicators/BADX", headers=h).status_code == 404
    body = client.get(f"{BASE}/indicators/AAA", headers=h).json()
    assert len(body["points"]) == 252 and body["ticker"] == "AAA"
    last = body["points"][-1]
    assert {"open", "high", "low", "close", "sma200", "bbUpper", "rsi", "macdHist", "atr"} <= set(last)
    assert all(p["sma200"] is not None for p in body["points"])     # computed over 2 years
    assert [r["key"] for r in body["readings"]] == ["trend", "rsi", "macd", "bollinger", "atr"]
    assert len(client.get(f"{BASE}/indicators/AAA?period=3mo", headers=h).json()["points"]) == 63

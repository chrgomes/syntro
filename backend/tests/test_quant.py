"""QuantStats risk numbers in the analytics, and the full report endpoint."""
import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers as admin_headers_for, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.db import SessionLocal  # noqa: E402
from app.marketdata import FakeProvider, MarketDataService, set_provider  # noqa: E402
from app.research.quant import risk_metrics  # noqa: E402

BASE = "/api/admin/market"


@pytest.fixture(autouse=True)
def fake_market():
    provider = FakeProvider()
    set_provider(provider)
    yield provider
    set_provider(None)


def _save(frames: dict[str, pd.Series]):
    with SessionLocal() as db:
        md = MarketDataService(db, FakeProvider({t: s.to_frame("Close") for t, s in frames.items()}))
        for t in frames:
            md.history(t, "5y")


def test_risk_numbers_match_formulas():
    spy = FakeProvider()._walk("SPY", 600)["Close"]
    r_spy = spy.pct_change()
    # a stock that moves twice as much as SPY each day, plus a little noise of its own
    noise = pd.Series(np.random.default_rng(7).normal(0, 0.002, len(spy)), index=spy.index)
    r_lev = (2 * r_spy + noise).fillna(0)
    lev = 50 * (1 + r_lev).cumprod()
    _save({"SPY": spy, "LEV": lev})
    with SessionLocal() as db:
        risk = risk_metrics(db, ["LEV", "SPY", "NONE"], "SPY")

    assert set(risk) == {"LEV", "SPY"}
    year = lev[lev.index > lev.index[-1] - pd.DateOffset(years=1)].pct_change().dropna()
    m = risk["LEV"]
    assert m["riskDays"] == len(year)
    assert m["sharpe1y"] == pytest.approx(year.mean() / year.std() * np.sqrt(252))
    downside = np.sqrt((year[year < 0] ** 2).sum() / len(year))
    assert m["sortino1y"] == pytest.approx(year.mean() / downside * np.sqrt(252))
    assert m["winRate1y"] == pytest.approx((year > 0).sum() / (year != 0).sum())
    assert m["beta1y"] == pytest.approx(2, abs=0.05)
    assert risk["SPY"]["beta1y"] == 1.0
    years = (lev.index[-1] - lev.index[0]).days / 365.25
    assert m["cagr"] == pytest.approx((lev.iloc[-1] / lev.iloc[0]) ** (1 / years) - 1)
    assert m["cagrSince"] == lev.index[0].date().isoformat()


def test_short_history_has_no_risk_numbers():
    short = FakeProvider()._walk("NEW", 30)["Close"]
    _save({"NEW": short})
    with SessionLocal() as db:
        m = risk_metrics(db, ["NEW"], "SPY")["NEW"]
    assert m["sharpe1y"] is None and m["beta1y"] is None and m["cagr"] is None


def test_analytics_include_risk(client):
    admin_headers = admin_headers_for(client)
    client.post(f"{BASE}/watchlist", json={"ticker": "AAA"}, headers=admin_headers)
    client.post(f"{BASE}/refresh", headers=admin_headers)
    body = client.get(f"{BASE}/analytics", headers=admin_headers).json()
    assert body["betaBenchmark"] == "SPY"
    aaa = next(s for s in body["stats"] if s["ticker"] == "AAA")
    assert aaa["risk"]["sharpe1y"] is not None and aaa["risk"]["beta1y"] is not None


def test_report(client):
    assert client.get(f"{BASE}/report/AAA").status_code == 401
    admin_headers = admin_headers_for(client)
    res = client.get(f"{BASE}/report/AAA", headers=admin_headers)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/html")
    assert "AAA vs SPY" in res.text
    assert "qtpylib.io" not in res.text and "<svg" in res.text
    assert "default-src 'none'" in res.headers["content-security-policy"]
    head = res.text.split("</head>")[0]
    assert 'http-equiv="Content-Security-Policy"' in head and "<title>AAA vs SPY" in head
    assert "Strategy" not in res.text                    # columns are named after the tickers
    assert "onload" not in res.text and "<script" not in res.text.lower()


def test_report_needs_history(client, fake_market):
    admin_headers = admin_headers_for(client)
    fake_market.frames["TINY"] = FakeProvider()._walk("TINY", 40)
    assert client.get(f"{BASE}/report/TINY", headers=admin_headers).status_code == 400
    assert client.get(f"{BASE}/report/BADX", headers=admin_headers).status_code == 404

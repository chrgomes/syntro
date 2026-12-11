"""Portfolio risk: VaR, contributions, stress tests, shocks and position sizing."""
import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import risk  # noqa: E402
from app.portfolio import service  # noqa: E402

BASE = "/api/admin/portfolios"


@pytest.fixture(autouse=True)
def fake_market():
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=2600)
    usdcad = pd.DataFrame({"Close": np.linspace(1.25, 1.38, len(idx))}, index=idx)   # a realistic rate
    provider = FakeProvider(frames={"USDCAD=X": usdcad})
    set_provider(provider)
    service._deep_fetched.clear()
    yield provider
    set_provider(None)


def walk(seed, days=300, end="2026-06-30", vol=0.01, start=100.0):
    idx = pd.bdate_range(end=end, periods=days)
    rng = np.random.default_rng(seed)
    return pd.Series(start * np.exp(np.cumsum(rng.normal(0, vol, days))), index=idx)


def test_var_es_on_known_returns():
    r = pd.Series(np.linspace(-0.05, 0.05, 101))           # -5% .. +5% in 0.1% steps
    out = risk.var_es(r, 10_000)
    v95 = out["95"]
    assert v95["var1dPct"] == pytest.approx(0.045)         # 5th percentile: the 6th worst of 101
    assert v95["var1d"] == pytest.approx(450)
    assert v95["es1dPct"] == pytest.approx(0.0475)         # average of the six worst, -5% .. -4.5%
    assert v95["var10dPct"] == pytest.approx(0.045 * math.sqrt(10))
    assert out["99"]["var1dPct"] > v95["var1dPct"]


def test_contributions_add_up_and_cash_dampens():
    closes = {"AAA": walk(1, vol=0.02), "BBB": walk(2, vol=0.01)}
    holdings = [{"ticker": "AAA", "marketValueBase": 5000}, {"ticker": "BBB", "marketValueBase": 5000}]
    full = risk.analyze(holdings, 10_000, {"USD": 0.0}, "USD", closes, None, {})
    shares = {c["ticker"]: c["riskShare"] for c in full["contributions"]}
    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["AAA"] > shares["BBB"]                   # twice as volatile: more of the risk
    assert full["days"] == 252 and full["var"]["95"]["var1d"] > 0

    half = risk.analyze(holdings, 20_000, {"USD": 10_000.0}, "USD", closes, None, {})
    assert half["volatility"] == pytest.approx(full["volatility"] / 2)
    assert half["var"]["95"]["var1d"] == pytest.approx(full["var"]["95"]["var1d"], rel=1e-9)   # same money at risk


def test_currency_conversion_in_returns():
    """A US stock whose price never moves still swings in CAD with the exchange rate."""
    idx = pd.bdate_range(end="2026-06-30", periods=100)
    flat = pd.Series(100.0, index=idx)
    fx = pd.Series(np.linspace(1.30, 1.43, 100), index=idx)
    rets = risk.returns_matrix({"AAA": flat}, "CAD", fx)
    assert rets["AAA"].iloc[-1] > 0 and (rets["AAA"] > 0).all()
    assert risk.returns_matrix({"AAA": flat}, "USD", fx)["AAA"].abs().max() == 0


def test_stress_replays_actual_and_estimates_the_rest():
    idx = pd.bdate_range("2019-12-02", "2020-04-30")
    spy = pd.Series(100.0, index=idx)
    spy[idx >= "2020-03-23"] = 70.0                        # the market falls 30% over the COVID window
    old = spy * 2                                          # moved exactly with the market
    young = walk(3, days=300, end="2026-06-30")            # listed long after
    bench = {"SPY": spy, "XIU.TO": spy}
    holdings = [{"ticker": "OLD", "marketValueBase": 6000}, {"ticker": "YNG", "marketValueBase": 4000}]
    b = {"OLD": 1.0, "YNG": 1.5}
    out = risk.stress(holdings, {"USD": 0.0}, "USD", {"OLD": old, "YNG": young}, None, bench, b)
    covid = next(s for s in out if s["key"] == "covid-2020")
    rows = {r["ticker"]: r for r in covid["holdings"]}
    assert rows["OLD"]["how"] == "actual" and rows["OLD"]["change"] == pytest.approx(-0.30)
    assert rows["YNG"]["how"] == "estimated" and rows["YNG"]["change"] == pytest.approx(-0.45)
    assert covid["pnl"] == pytest.approx(-1800 - 1800) and covid["estimated"] == 1
    assert covid["change"] == pytest.approx(-0.36) and covid["market"] == pytest.approx(-0.30)
    bear = next(s for s in out if s["key"] == "bear-2022")  # no benchmark prices then: unknown
    assert bear["unknown"] == 2 and bear["pnl"] is None


def test_shocks_by_beta_and_currency():
    held = [{"ticker": "AAPL", "marketValueBase": 7000}, {"ticker": "RY.TO", "marketValueBase": 3000}]
    out = {s["key"]: s for s in risk.shocks(held, {"CAD": 0.0, "USD": 1000.0}, "CAD", {"AAPL": 1.2, "RY.TO": None})}
    assert out["market-20"]["pnl"] == pytest.approx(7000 * -0.2 * 1.2 + 3000 * -0.2)
    assert out["usd-10"]["pnl"] == pytest.approx((7000 + 1000) * -0.10)      # US assets and US cash, in CAD
    assert out["usd+10"]["pnl"] == pytest.approx((7000 + 1000) * 0.10)
    usd_base = {s["key"]: s for s in risk.shocks(held, {"USD": 0.0}, "USD", {})}
    assert usd_base["usd-10"]["pnl"] == pytest.approx(3000 * (1 / 0.9 - 1))   # Canadian shares worth more in USD


def test_position_size():
    r = risk.size(total=100_000, entry=50, stop=45, fx=1.0, risk_pct=1, max_pct=20)
    assert r["shares"] == 200 and r["limitedBy"] == "risk" and r["lossAtStop"] == pytest.approx(1000)
    capped = risk.size(total=100_000, entry=50, stop=49.5, fx=1.0, risk_pct=1, max_pct=20)
    assert capped["shares"] == 400 and capped["limitedBy"] == "cap"           # 20% of 100k at $50
    cash = risk.size(total=100_000, entry=50, stop=45, fx=1.35, risk_pct=1, max_pct=20, cash_base=5000)
    assert cash["limitedBy"] == "cash" and cash["cost"] <= 5000
    with pytest.raises(ValueError):
        risk.size(total=100_000, entry=50, stop=55, fx=1.0, risk_pct=1, max_pct=20)


def test_risk_and_size_endpoints(client, fake_market):
    h = admin_headers(client)
    pid = client.post(BASE, json={"name": "Paper", "base_currency": "CAD", "kind": "paper", "starting_cash": 50_000},
                      headers=h).json()["id"]
    empty = client.get(f"{BASE}/{pid}/risk", headers=h).json()
    assert empty["contributions"] == [] and empty["var"] is None

    for t, q in (("RY.TO", 50), ("AAPL", 20)):
        r = client.post(f"{BASE}/{pid}/trade", json={"side": "buy", "ticker": t, "quantity": q}, headers=h)
        assert r.status_code == 201, r.text
    r = client.get(f"{BASE}/{pid}/risk", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["benchmark"] == "XIU.TO" and body["days"] == risk.RISK_DAYS
    assert sum(c["riskShare"] for c in body["contributions"]) == pytest.approx(1.0)
    assert {s["key"] for s in body["stress"]} == {s.key for s in risk.SCENARIOS}
    assert all(s["pnl"] is not None for s in body["stress"])          # ten years fetched: every window covered
    assert ("history", "AAPL", "10y") in fake_market.calls
    calls = len(fake_market.calls)
    client.get(f"{BASE}/{pid}/risk", headers=h)
    assert not any(c[2] == "10y" for c in fake_market.calls[calls:] if c[0] == "history")   # once is enough

    s = client.get(f"{BASE}/{pid}/size", params={"ticker": "MSFT", "risk_pct": 1}, headers=h)
    assert s.status_code == 200, s.text
    s = s.json()
    assert s["currency"] == "USD" and s["fx"] > 1 and s["stop"] < s["entry"] and s["shares"] >= 0
    assert s["lossAtStop"] <= s["riskBudget"] + 1e-6
    bad = client.get(f"{BASE}/{pid}/size", params={"ticker": "MSFT", "entry": 100, "stop": 110}, headers=h)
    assert bad.status_code == 422 and "below" in bad.json()["detail"]
    assert client.get(f"{BASE}/{pid}/size", params={"ticker": "BADX"}, headers=h).status_code == 422

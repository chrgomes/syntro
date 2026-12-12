"""Benchmark comparison and the trade journal."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import benchmark, engine, journal  # noqa: E402
from app.portfolio.engine import Tx  # noqa: E402

BASE = "/api/admin/portfolios"
D = date
SAME = lambda c, d: 1.0  # noqa: E731


# ---------- benchmark ----------
def test_unadjust_recovers_closes_before_dividends():
    idx = pd.bdate_range("2025-01-06", periods=6)
    raw = pd.Series([100.0, 101, 102, 100, 101, 102], index=idx)
    divs = pd.Series([2.0], index=[idx[3]])                    # ex-date: day 4
    adjusted = raw.copy()
    adjusted[:3] *= 1 - 2.0 / raw.iloc[2]
    assert benchmark.unadjust(adjusted, divs).tolist() == pytest.approx(raw.tolist())
    assert benchmark.unadjust(adjusted, pd.Series(dtype=float)).equals(adjusted)


def test_holding_the_benchmark_matches_it_whatever_the_deposits():
    idx = pd.bdate_range("2024-01-02", periods=300)
    rng = np.random.default_rng(1)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, 300))), index=idx)
    d1, d2 = idx[0].date(), idx[150].date()
    txs = [Tx("deposit", d1, "USD", amount=10_000, id=1), Tx("buy", d1, "USD", "SPY", 10_000 / close.iloc[0], close.iloc[0], id=2),
           Tx("deposit", d2, "USD", amount=5_000, id=3), Tx("buy", d2, "USD", "SPY", 5_000 / close.iloc[150], close.iloc[150], id=4)]
    hist = engine.history(txs, "USD", {"SPY": close}, None, idx[-1].date())
    out = benchmark.compare(hist, close, "SPY", "S&P 500")
    total = next(p for p in out["periods"] if p["key"] == "all")
    assert total["portfolio"] == pytest.approx(close.iloc[-1] / close.iloc[0] - 1)      # the deposit isn't a gain
    assert total["difference"] == pytest.approx(0, abs=1e-9)
    assert out["sameMoney"]["benchmark"] == pytest.approx(out["sameMoney"]["portfolio"])
    assert out["sameMoney"]["moneyIn"] == pytest.approx(15_000)
    assert out["stats"]["beta"] == pytest.approx(1.0) and out["stats"]["correlation"] == pytest.approx(1.0)
    assert {p["key"] for p in out["periods"]} >= {"1m", "3m", "1y", "all"}
    assert out["curve"][0]["strategy"] == 1.0 and out["curve"][-1]["hold"] == pytest.approx(1 + total["benchmark"])

    # trades without deposits (cash below zero) compare the same way
    no_cash = [t for t in txs if t.kind == "buy"]
    out2 = benchmark.compare(engine.history(no_cash, "USD", {"SPY": close}, None, idx[-1].date()), close, "SPY", "S&P 500")
    assert next(p for p in out2["periods"] if p["key"] == "all")["difference"] == pytest.approx(0, abs=1e-9)


# ---------- journal ----------
def closes(values, start="2025-01-06"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_trade_grouping_result_and_r():
    c = closes([100, 105, 110, 115, 120, 125, 120])
    txs = [Tx("buy", D(2025, 1, 6), "USD", "AAA", 10, 100, id=1),
           Tx("buy", D(2025, 1, 8), "USD", "AAA", 10, 110, id=2),
           Tx("sell", D(2025, 1, 10), "USD", "AAA", 5, 120, id=3),
           Tx("sell", D(2025, 1, 14), "USD", "AAA", 15, 120, id=4),
           Tx("buy", D(2025, 1, 14), "USD", "AAA", 1, 120, id=5)]         # a new trade
    notes = {1: journal.Note(setup="Breakout", stop=90, target=130, confidence=4),
             4: journal.Note(lesson="Took profit early")}
    out = journal.trades(txs, notes, SAME, {"AAA": c}, {"AAA": 121.0}, D(2025, 1, 20))
    new, old = out
    assert new["open"] and new["unrealized"] == pytest.approx(1.0) and new["plan"] == "no_plan"
    assert not old["open"] and old["gain"] == pytest.approx(20 * 120 - 2100) and old["buys"] == 2
    assert old["risk"] == pytest.approx(100) and old["r"] == pytest.approx(3.0)
    assert old["returnPct"] == pytest.approx(300 / 2100) and old["days"] == 8
    assert old["setup"] == "Breakout" and old["confidence"] == 4 and old["lesson"] == "Took profit early"
    assert old["plan"] == "closed_early"                       # the target (130) never reached


def test_plan_outcomes_and_splits():
    def run(values, sell_day, sell_price, stop=95, target=None):
        txs = [Tx("buy", D(2025, 1, 6), "USD", "AAA", 10, 100, id=1),
               Tx("sell", sell_day, "USD", "AAA", 10, sell_price, id=2)]
        (t,) = journal.trades(txs, {1: journal.Note(stop=stop, target=target)}, SAME, {"AAA": closes(values)}, {}, D(2025, 3, 1))
        return t
    dip = [100, 98, 94, 93, 92, 91, 90, 89, 88, 87]           # below 95 from Jan 8
    kept = run(dip, D(2025, 1, 9), 93)
    assert kept["plan"] == "kept_stop" and kept["stopDay"] == "2025-01-08"
    broke = run(dip, D(2025, 1, 17), 87)
    assert broke["plan"] == "broke_stop" and broke["extraLoss"] == pytest.approx(130 - 50)
    hit = run([100, 105, 111, 90], D(2025, 1, 9), 92, target=110)
    assert hit["plan"] == "hit_target" and hit["targetDay"] == "2025-01-08"

    # a 4-for-1 split: the stop of 360 (pre-split) is 90 on today's closes
    txs = [Tx("buy", D(2025, 1, 6), "USD", "AAA", 10, 400, id=1), Tx("split", D(2025, 1, 7), "USD", "AAA", 4, id=2),
           Tx("sell", D(2025, 1, 9), "USD", "AAA", 40, 88, id=3)]
    (t,) = journal.trades(txs, {1: journal.Note(stop=360)}, SAME, {"AAA": closes([100, 95, 89, 88])}, {}, D(2025, 3, 1))
    assert t["plan"] == "kept_stop" and t["gain"] == pytest.approx(40 * 88 - 4000) and t["r"] == pytest.approx(-480 / 400)


def test_stats_and_agreement():
    rows = [{"open": False, "gain": g, "returnPct": g / 1000, "r": r, "days": 10, "setup": s, "confidence": c,
             "plan": p, "agreed": a, "gainCad": g, "extraLossCad": x}
            for g, r, s, c, p, a, x in [(200, 2.0, "Breakout", 4, "hit_target", True, 0),
                                        (-100, -1.0, "Breakout", 4, "kept_stop", True, 0),
                                        (-300, -3.0, "Dip", 2, "broke_stop", False, 200),
                                        (50, None, "", None, "no_plan", None, 0)]]
    rows.append({**rows[0], "open": True})
    s = journal.stats(rows)
    assert s["overall"]["trades"] == 4 and s["overall"]["winRate"] == 0.5 and s["open"] == 1
    assert s["overall"]["avgR"] == pytest.approx(-2 / 3) and s["overall"]["gainCad"] == -150
    bo = s["bySetup"][0]
    assert bo["setup"] == "Breakout" and bo["trades"] == 2 and bo["avgR"] == pytest.approx(0.5)
    assert s["bySetup"][-1]["setup"] == ""
    assert next(p for p in s["plan"] if p["plan"] == "broke_stop")["extraLossCad"] == 200
    assert {a["key"] for a in s["agreement"]} == {"agreed", "against", "none"}
    assert journal.agreed({"score": 75, "forecast": {"direction": "up"}}) is True
    assert journal.agreed({"score": 75, "forecast": {"direction": "down"}}) is False
    assert journal.agreed({"score": 55}) is None


# ---------- API ----------
@pytest.fixture()
def market():
    idx = pd.bdate_range(end=pd.offsets.BDay().rollback(pd.Timestamp.today().normalize()), periods=1300, name="Date")
    provider = FakeProvider({"USDCAD=X": pd.DataFrame({"Close": np.full(len(idx), 1.35)}, index=idx)})
    set_provider(provider)
    yield idx
    set_provider(None)


def test_journal_and_benchmark_api(client, market):
    h = admin_headers(client)
    pid = client.post(BASE, json={"name": "Tracked", "base_currency": "USD"}, headers=h).json()["id"]
    url = f"{BASE}/{pid}"
    d0, d1 = market[-300].date().isoformat(), market[-100].date().isoformat()
    assert client.post(f"{url}/transactions", json={"kind": "deposit", "day": d0, "amount": 20_000}, headers=h).status_code == 201
    bad = client.post(f"{url}/transactions", json={"kind": "buy", "day": d0, "ticker": "AAA", "quantity": 10, "price": 100,
                                                   "journal": {"stop": 120}}, headers=h)
    assert bad.status_code == 422 and "below the buy price" in bad.json()["detail"]
    assert len(client.get(url, headers=h).json()["transactions"]) == 1              # nothing saved
    r = client.post(f"{url}/transactions", json={"kind": "buy", "day": d0, "ticker": "AAA", "quantity": 10, "price": 100,
                                                 "journal": {"setup": "Breakout", "reason": "New high", "stop": 90,
                                                             "target": 150, "confidence": 4}}, headers=h)
    assert r.status_code == 201, r.text
    buy = next(t for t in r.json()["transactions"] if t["kind"] == "buy")
    assert buy["journal"]["setup"] == "Breakout" and buy["journal"]["snapshot"]["day"] == d0
    assert buy["journal"]["snapshot"]["rsi"] is not None
    sell = client.post(f"{url}/transactions", json={"kind": "sell", "day": d1, "ticker": "AAA", "quantity": 10,
                                                    "price": 120}, headers=h).json()
    sid = next(t["id"] for t in sell["transactions"] if t["kind"] == "sell")
    r = client.put(f"{url}/transactions/{sid}/journal", json={"lesson": "Sold into strength", "stop": 50}, headers=h)
    assert r.status_code == 200 and next(t for t in r.json()["transactions"] if t["id"] == sid)["journal"]["stop"] is None

    j = client.get("/api/admin/journal", headers=h).json()
    (t,) = j["trades"]
    assert t["gain"] == pytest.approx(200) and t["r"] == pytest.approx(2.0) and t["lesson"] == "Sold into strength"
    assert j["setups"] == ["Breakout"] and j["stats"]["overall"]["trades"] == 1
    assert j["stats"]["overall"]["gainCad"] == pytest.approx(200 * 1.35)
    csv = client.get("/api/admin/journal/export.csv", headers=h)
    assert csv.status_code == 200 and "Breakout" in csv.text and "Sold into strength" in csv.text
    assert client.delete(f"{url}/transactions/{sid}/journal", headers=h).status_code == 200
    assert client.get(f"/api/admin/journal?portfolio_id={pid}", headers=h).json()["trades"][0]["lesson"] == ""

    b = client.get(f"{url}/benchmark", headers=h)
    assert b.status_code == 200, b.text
    b = b.json()
    assert b["ticker"] == "SPY" and b["periods"][-1]["key"] == "all" and b["sameMoney"]["moneyIn"] == pytest.approx(20_000)
    assert client.patch(url, json={"benchmark": "xiu.to"}, headers=h).json()["benchmark"] == "XIU.TO"
    b = client.get(f"{url}/benchmark", headers=h).json()
    assert b["ticker"] == "XIU.TO" and b["saved"] == "XIU.TO"
    assert client.patch(url, json={"benchmark": ""}, headers=h).json()["benchmark"] == "SPY"
    assert client.get(f"{url}/benchmark?ticker=VOD.L", headers=h).status_code == 422


def test_paper_trade_and_order_journal(client, market):
    h = admin_headers(client)
    pid = client.post(BASE, json={"name": "P", "base_currency": "USD", "kind": "paper", "starting_cash": 50_000},
                      headers=h).json()["id"]
    url = f"{BASE}/{pid}"
    r = client.post(f"{url}/trade", json={"side": "buy", "ticker": "AAA", "quantity": 5,
                                          "journal": {"setup": "Test", "confidence": 3}}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["filled"]["journal"]["setup"] == "Test"
    price = r.json()["holdings"][0]["price"]
    # a limit buy above the market fills at once, with its note; a stop above the fill price is left out
    r = client.post(f"{url}/orders", json={"side": "buy", "type": "limit", "ticker": "AAA", "quantity": 1,
                                           "price": round(price * 1.5, 2), "journal": {"setup": "Limit",
                                           "stop": round(price * 1.2, 2), "reason": "Testing"}}, headers=h)
    assert r.status_code in (200, 201), r.text
    filled = [t for t in client.get(url, headers=h).json()["transactions"] if t["journal"] and t["journal"]["setup"] == "Limit"]
    assert len(filled) == 1 and filled[0]["journal"]["stop"] is None and "left out" in filled[0]["journal"]["reason"]


def test_rebase_refetches_closes_saved_before_an_event(market):
    from datetime import datetime

    from app.db import SessionLocal
    from app.marketdata import market_data
    from app.marketdata import service as md_service
    from app.models import PriceBar

    md_service._rebased.clear()
    with SessionLocal() as db:
        md = market_data(db)
        md.history("AAA", "1y")
        for b in db.query(PriceBar).filter(PriceBar.ticker == "AAA"):
            b.fetched_at, b.close = datetime(2020, 1, 1), b.close * 2        # saved long ago, on an older basis
        db.commit()
        ex = market[-20]
        events = pd.DataFrame({"Dividends": [0.5], "Splits": [0.0]}, index=pd.DatetimeIndex([ex], name="Date"))
        assert md.rebase("AAA", events) is True
        fresh = md.provider.history("AAA", "1y")["Close"]
        assert md.stored("AAA")["Close"].iloc[0] == pytest.approx(fresh.iloc[0])
        assert md.rebase("AAA", events) is False                             # once per event

"""Portfolios: the ledger engine (cost, gains, currencies, history) and the API."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import engine  # noqa: E402
from app.portfolio.engine import LedgerError, Tx  # noqa: E402

BASE = "/api/admin/portfolios"
D = date


def fx_const(rate):
    return lambda frm, to, day: 1.0 if frm == to else (rate if frm == "USD" else 1 / rate)


def test_listing_currency():
    assert engine.listing_currency("SHOP.TO") == "CAD" and engine.listing_currency("AAPL") == "USD"


def test_average_cost_and_realized_gain():
    txs = [
        Tx("deposit", D(2025, 1, 2), "USD", amount=3000),
        Tx("buy", D(2025, 1, 3), "USD", "AAA", 10, 100, fee=5),
        Tx("buy", D(2025, 2, 3), "USD", "AAA", 10, 120),
        Tx("sell", D(2025, 3, 3), "USD", "AAA", 5, 130, fee=5),
    ]
    led = engine.replay(txs, "USD", fx_const(1))
    p = led.positions["AAA"]
    assert p.quantity == 15 and p.cost_local == pytest.approx(2205 * 0.75)
    assert led.realized_base == pytest.approx(645 - 551.25)
    assert led.cash["USD"] == pytest.approx(3000 - 1005 - 1200 + 645)
    assert led.fees_base == 10 and led.net_deposits_base == 3000
    val = engine.value(led, {"AAA": 140}, {"AAA": 138}, lambda c: 1.0)
    s = val["summary"]
    assert s["investedValue"] == 2100 and s["cashValue"] == pytest.approx(1440)
    assert s["unrealized"] == pytest.approx(2100 - 1653.75) and s["dayChange"] == pytest.approx(30)
    assert s["gain"] == pytest.approx(2100 + 1440 - 3000)
    assert val["holdings"][0]["averageCost"] == pytest.approx(110.25)
    # shares bought on the latest close's day didn't make the move from the close before
    assert engine.value(led, {"AAA": 140}, {"AAA": 138}, lambda c: 1.0, {"AAA": 5})["summary"]["dayChange"] == 10


def test_currency_cost_fixed_at_trade_date():
    rates = {D(2025, 1, 3): 1.30, D(2025, 6, 2): 1.40}
    fx = lambda frm, to, day: 1.0 if frm == to else rates[day]  # noqa: E731
    led = engine.replay([Tx("buy", D(2025, 1, 3), "USD", "AAA", 10, 100)], "CAD", fx)
    assert led.positions["AAA"].cost_base == pytest.approx(1300)
    val = engine.value(led, {"AAA": 110}, {}, lambda c: 1.40 if c == "USD" else 1.0)
    h = val["holdings"][0]
    assert h["marketValueBase"] == pytest.approx(1540) and h["unrealizedBase"] == pytest.approx(240)
    # no deposit, so USD cash is -1000 (-1400 CAD): USD exposure nets to 1540 - 1400
    assert val["byCurrency"] == [{"currency": "USD", "valueBase": pytest.approx(140), "weight": pytest.approx(1.0)}]


def test_selling_more_than_held_and_paper_cash():
    with pytest.raises(LedgerError, match="only 0 held"):
        engine.replay([Tx("sell", D(2025, 1, 2), "USD", "AAA", 1, 10),
                       Tx("buy", D(2025, 1, 3), "USD", "AAA", 1, 10)], "USD", fx_const(1))
    buy = Tx("buy", D(2025, 1, 3), "USD", "AAA", 10, 100)
    engine.replay([buy], "USD", fx_const(1))                                    # tracked: cash may go negative
    with pytest.raises(LedgerError, match="Not enough USD cash"):
        engine.replay([Tx("deposit", D(2025, 1, 2), "USD", amount=999), buy], "USD", fx_const(1), paper=True)


def test_exchange_moves_both_currencies():
    txs = [Tx("deposit", D(2025, 1, 2), "CAD", amount=1400),
           Tx("exchange", D(2025, 1, 3), "CAD", quantity=1000, amount=1400),
           Tx("buy", D(2025, 1, 3), "USD", "AAA", 10, 100)]
    led = engine.replay(txs, "CAD", fx_const(1.4), paper=True)
    assert led.cash == {"CAD": pytest.approx(0), "USD": pytest.approx(0)}
    assert led.realized_base == 0 and led.net_deposits_base == 1400


def test_history():
    days = pd.bdate_range("2025-01-06", periods=10)
    close = pd.Series(np.linspace(100, 109, 10), index=days)
    fxs = pd.Series(1.35, index=days)
    txs = [Tx("deposit", D(2025, 1, 4), "CAD", amount=2000, id=1),          # a Saturday
           Tx("buy", D(2025, 1, 8), "USD", "AAA", 10, 102, id=2)]
    h = engine.history(txs, "CAD", {"AAA": close}, fxs, D(2025, 1, 17))
    assert h.index[0] == pd.Timestamp("2025-01-06") and len(h) == 10
    assert h["value"].iloc[0] == 2000 and h["netDeposits"].iloc[-1] == 2000
    assert h["invested"].iloc[2] == pytest.approx(10 * 102 * 1.35)          # Jan 8 close is 102
    assert h["value"].iloc[-1] == pytest.approx(2000 - 1020 * 1.35 + 10 * 109 * 1.35)


# ---------- API ----------
@pytest.fixture(autouse=True)
def fake_market():
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=1300, name="Date")
    set_provider(FakeProvider({"USDCAD=X": pd.DataFrame({"Close": 1.35}, index=idx)}))
    yield
    set_provider(None)


def test_tracked_portfolio(client):
    h = admin_headers(client)
    assert client.get(BASE).status_code == 401
    p = client.post(BASE, json={"name": "TFSA", "base_currency": "CAD"}, headers=h).json()
    pid, url = p["id"], f"{BASE}/{p['id']}"
    today = date.today().isoformat()
    r = client.post(f"{url}/transactions", json={"kind": "deposit", "day": "2025-01-02", "amount": 10000}, headers=h)
    assert r.status_code == 201, r.text
    r = client.post(f"{url}/transactions", json={"kind": "buy", "day": "2025-01-03", "ticker": "AAA", "quantity": 10,
                                                 "price": 50, "fee": 1}, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    hold = body["holdings"][0]
    assert hold["currency"] == "USD" and hold["costBase"] == pytest.approx(501 * 1.35)
    assert body["fxRate"]["usdcad"] == pytest.approx(1.35) and body["history"][0]["date"] == "2025-01-02"
    assert {c["currency"] for c in body["cash"]} == {"CAD", "USD"}
    sell = client.post(f"{url}/transactions", json={"kind": "sell", "day": "2025-02-03", "ticker": "AAA",
                                                    "quantity": 4, "price": 60}, headers=h)
    assert sell.status_code == 201
    too_many = client.post(f"{url}/transactions", json={"kind": "sell", "day": today, "ticker": "AAA",
                                                        "quantity": 7, "price": 60}, headers=h)
    assert too_many.status_code == 422 and "only 6 held" in too_many.json()["detail"]
    future = client.post(f"{url}/transactions", json={"kind": "deposit", "day": "2999-01-01", "amount": 1}, headers=h)
    assert future.status_code == 422
    foreign = client.post(f"{url}/transactions", json={"kind": "buy", "day": today, "ticker": "VOD.L",
                                                       "quantity": 1, "price": 1}, headers=h)
    assert foreign.status_code == 422 and "US and Canadian" in foreign.json()["detail"]
    bad_rate = client.post(f"{url}/transactions", json={"kind": "exchange", "day": today, "currency": "CAD",
                                                        "amount": 100, "quantity": 100}, headers=h)
    assert bad_rate.status_code == 422 and "10%" in bad_rate.json()["detail"]

    detail = client.get(url, headers=h).json()
    s = detail["summary"]
    assert s["realized"] == pytest.approx(4 * 60 * 1.35 - 501 * 0.4 * 1.35)
    assert s["netDeposits"] == 10000 and len(detail["transactions"]) == 3
    buy_id = next(t["id"] for t in detail["transactions"] if t["kind"] == "buy")
    assert client.delete(f"{url}/transactions/{buy_id}", headers=h).status_code == 409   # the sale needs it
    sell_id = next(t["id"] for t in detail["transactions"] if t["kind"] == "sell")
    assert client.delete(f"{url}/transactions/{sell_id}", headers=h).status_code == 200
    assert client.post(f"{url}/trade", json={"side": "buy", "ticker": "AAA", "quantity": 1}, headers=h).status_code == 409
    listed = client.get(BASE, headers=h).json()
    assert listed[0]["holdings"] == 1 and listed[0]["summary"]["totalValue"] > 0
    assert client.post(f"{url}/refresh", headers=h).json()["refreshed"] == ["AAA", "USDCAD=X"]
    assert client.delete(url, headers=h).status_code == 204 and client.get(url, headers=h).status_code == 404


def test_paper_portfolio(client):
    h = admin_headers(client)
    assert client.post(BASE, json={"name": "P", "base_currency": "CAD", "kind": "paper"}, headers=h).status_code == 422
    p = client.post(BASE, json={"name": "Paper", "base_currency": "CAD", "kind": "paper", "starting_cash": 10000},
                    headers=h).json()
    url = f"{BASE}/{p['id']}"
    assert p["summary"]["cashValue"] == 10000
    r = client.post(f"{url}/trade", json={"side": "buy", "ticker": "AAA", "quantity": 5}, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["converted"]["kind"] == "exchange" and body["converted"]["currency"] == "CAD"
    usd = next(c for c in body["cash"] if c["currency"] == "USD")["amount"]
    assert -0.005 <= usd < 0.05                                       # just enough converted
    assert body["filled"]["quantity"] == 5 and body["holdings"][0]["ticker"] == "AAA"
    assert body["summary"]["dayChange"] == 0                          # bought today
    assert "US$1 = $1.3500" in body["converted"]["note"] and "UTC" in body["filled"]["note"]
    r2 = client.post(f"{url}/trade", json={"side": "buy", "ticker": "BBB.TO", "quantity": 1}, headers=h).json()
    assert r2["converted"] is None                                    # CAD stock, CAD cash
    sell = client.post(f"{url}/trade", json={"side": "sell", "ticker": "AAA", "quantity": 2}, headers=h)
    assert sell.status_code == 201 and sell.json()["converted"] is None
    huge = client.post(f"{url}/trade", json={"side": "buy", "ticker": "AAA", "quantity": 1e6}, headers=h)
    assert huge.status_code == 422 and "Not enough cash" in huge.json()["detail"]
    detail = client.get(url, headers=h).json()
    assert len(detail["transactions"]) == 5                           # deposit, exchange, 2 buys, sell; no half trade
    tid = detail["transactions"][0]["id"]
    assert client.delete(f"{url}/transactions/{tid}", headers=h).status_code == 409
    manual = client.post(f"{url}/transactions", json={"kind": "buy", "day": date.today().isoformat(), "ticker": "AAA",
                                                      "quantity": 1, "price": 1}, headers=h)
    assert manual.status_code == 409

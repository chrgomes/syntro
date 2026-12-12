"""Stock splits in the ledger, and dividends and splits suggested from the market data."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import actions, engine, tax  # noqa: E402
from app.portfolio.engine import LedgerError, Tx  # noqa: E402

BASE = "/api/admin/portfolios"
D = date
SAME = lambda frm, to, day: 1.0  # noqa: E731


def events(rows):
    """[(day, dividend, split)] -> an actions frame."""
    idx = pd.DatetimeIndex([pd.Timestamp(d) for d, _, _ in rows], name="Date")
    return pd.DataFrame({"Dividends": [x for _, x, _ in rows], "Splits": [s for _, _, s in rows]}, index=idx)


# ---------- engine ----------
def test_split_multiplies_shares_and_keeps_cost():
    txs = [Tx("deposit", D(2024, 1, 2), "USD", amount=10_000, id=1),
           Tx("buy", D(2024, 1, 3), "USD", "AAA", 10, 400, id=2),
           Tx("split", D(2024, 6, 10), "USD", "AAA", 4, id=3),
           Tx("sell", D(2024, 7, 1), "USD", "AAA", 20, 110, id=4)]
    led = engine.replay(txs, "USD", SAME)
    p = led.positions["AAA"]
    assert p.quantity == pytest.approx(20) and p.cost_local == pytest.approx(2000)
    assert led.realized_base == pytest.approx(20 * 110 - 2000)
    assert led.cash["USD"] == pytest.approx(10_000 - 4000 + 2200)
    assert engine.shares(txs, before=D(2024, 6, 10)) == {"AAA": 10}
    assert engine.shares(txs, through=D(2024, 6, 10)) == {"AAA": 40}
    # selling post-split shares before the split is recorded fails
    with pytest.raises(LedgerError, match="only 10 held"):
        engine.replay([t for t in txs if t.kind != "split"], "USD", SAME)
    with pytest.raises(LedgerError, match="No BBB held"):
        engine.replay(txs + [Tx("split", D(2024, 6, 10), "USD", "BBB", 2, id=5)], "USD", SAME)


def test_split_takes_effect_before_trades_on_its_day():
    txs = [Tx("buy", D(2024, 1, 3), "USD", "AAA", 10, 400, id=1),
           Tx("sell", D(2024, 6, 10), "USD", "AAA", 40, 100, id=2),       # entered first, sorted after the split
           Tx("split", D(2024, 6, 10), "USD", "AAA", 4, id=3)]
    assert "AAA" not in engine.replay(txs, "USD", SAME).positions


def test_history_counts_shares_in_split_adjusted_terms():
    days = pd.bdate_range("2024-06-03", periods=10)
    close = pd.Series(100.0, index=days)                 # adjusted: the pre-split $400 shows as $100
    txs = [Tx("buy", D(2024, 6, 3), "USD", "AAA", 10, 400, id=1),
           Tx("split", D(2024, 6, 10), "USD", "AAA", 4, id=2)]
    h = engine.history(txs, "USD", {"AAA": close}, None, D(2024, 6, 14))
    assert h["invested"].tolist() == pytest.approx([4000.0] * 10)


def test_tax_pool_after_split():
    def e(tx, pid=1):
        return tax.Entry(tx, pid, f"P{pid}", True)
    entries = [e(Tx("buy", D(2024, 1, 3), "CAD", "AAA.TO", 10, 400, id=1)),
               e(Tx("buy", D(2024, 1, 3), "CAD", "AAA.TO", 10, 400, id=2), pid=2),
               e(Tx("split", D(2024, 6, 10), "CAD", "AAA.TO", 4, id=3)),
               e(Tx("split", D(2024, 6, 10), "CAD", "AAA.TO", 4, id=4), pid=2),
               e(Tx("sell", D(2024, 9, 3), "CAD", "AAA.TO", 40, 120, id=5))]
    r = tax.report(entries, 2024, lambda c, d: 1.0)
    sale = r["sales"][0]
    assert sale["acb"] == pytest.approx(4000) and sale["gain"] == pytest.approx(800)
    assert r["holdings"] == [{"ticker": "AAA.TO", "quantity": pytest.approx(40), "acb": pytest.approx(4000),
                              "acbPerShare": pytest.approx(100)}]


# ---------- suggestions ----------
def test_suggestions():
    txs = [Tx("buy", D(2024, 1, 3), "USD", "AAA", 10, 400, id=1),
           Tx("dividend", D(2024, 3, 20), "USD", "AAA", amount=3.4, id=2),     # the March payment, already in
           Tx("buy", D(2024, 1, 3), "CAD", "BBB.TO", 100, 50, id=3)]
    ev = {"AAA": events([("2023-12-01", 0.25, 0), ("2024-03-05", 0.10, 0), ("2024-06-10", 0, 4),
                         ("2024-09-05", 0.11, 0)]),
          "BBB.TO": events([("2024-04-01", 0.5, 0), ("2030-01-01", 0.5, 0)])}
    today = D(2025, 1, 1)
    out = actions.suggest(txs, ev, set(), today)
    assert [(s["kind"], s["ticker"]) for s in out["items"]] == [("dividend", "BBB.TO"), ("split", "AAA")]
    assert out["waiting"] == {"AAA": 1}          # September's dividend waits for the split
    div, split = out["items"]
    assert div["gross"] == pytest.approx(50) and div["withholding"] == 0
    assert split["label"] == "4-for-1" and split["held"] == 10 and split["after"] == 40

    # the split recorded: September's dividend on 40 shares, at Yahoo's (already post-split) rate
    txs.append(Tx("split", D(2024, 6, 10), "USD", "AAA", 4, id=4))
    out = actions.suggest(txs, ev, {actions.Dismissed("BBB.TO", "dividend", D(2024, 4, 1))}, today)
    (sep,) = out["items"]
    assert sep["held"] == 40 and sep["gross"] == pytest.approx(4.4) and sep["withholding"] == 15
    e = actions.entry(sep, withholding=15)
    assert e["amount"] == pytest.approx(4.40 - 0.66) and "15% withheld" in e["note"]

    # a dividend before a recorded split is paid on the shares held then, at the pre-split rate
    txs2 = [Tx("buy", D(2024, 1, 3), "USD", "AAA", 10, 400, id=1), Tx("split", D(2024, 6, 10), "USD", "AAA", 4, id=2)]
    (march, sep2) = actions.suggest(txs2, ev, set(), today)["items"]
    assert march["held"] == 10 and march["perShare"] == pytest.approx(0.40) and march["gross"] == pytest.approx(4.0)
    assert actions.split_label(0.1) == "1-for-10" and actions.split_label(1.5) == "3-for-2"


# ---------- API ----------
@pytest.fixture()
def market():
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=1300, name="Date")
    today = date.today()
    ex_split, ex_div, ex_late = today - timedelta(days=200), today - timedelta(days=100), today - timedelta(days=300)
    provider = FakeProvider({"USDCAD=X": pd.DataFrame({"Close": np.full(len(idx), 1.35)}, index=idx)},
                            actions={"AAA": events([(ex_late, 0.05, 0), (ex_split, 0, 2), (ex_div, 0.30, 0)])})
    set_provider(provider)
    yield {"split": ex_split, "div": ex_div, "late": ex_late}
    set_provider(None)


def test_actions_api(client, market):
    h = admin_headers(client)
    pid = client.post(BASE, json={"name": "Taxable", "base_currency": "USD"}, headers=h).json()["id"]
    url = f"{BASE}/{pid}"
    start = (market["late"] - timedelta(days=30)).isoformat()
    for body in ({"kind": "deposit", "day": start, "amount": 10_000},
                 {"kind": "buy", "day": start, "ticker": "AAA", "quantity": 10, "price": 100}):
        assert client.post(f"{url}/transactions", json=body, headers=h).status_code == 201

    a = client.get(f"{url}/actions", headers=h).json()
    (split,) = a["items"]                                    # both dividends wait for the split
    assert split["kind"] == "split" and split["day"] == market["split"].isoformat()
    assert a["waiting"] == {"AAA": 2} and a["failed"] == [] and a["dismissed"] == 0

    r = client.post(f"{url}/actions/apply", json={"items": [{"id": split["id"]}]}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["added"] == 1 and body["portfolio"]["holdings"][0]["quantity"] == pytest.approx(20)
    late, div = body["actions"]["items"]
    assert late["held"] == 10 and late["perShare"] == pytest.approx(0.10)    # Yahoo's 0.05 times the split after it
    assert late["gross"] == pytest.approx(1.0) and late["withholding"] == 15
    assert div["held"] == 20 and div["gross"] == pytest.approx(6.0)

    d = client.post(f"{url}/actions/dismiss", json={"ids": [late["id"]]}, headers=h).json()
    assert d["dismissed"] == 1 and d["actions"]["dismissed"] == 1 and len(d["actions"]["items"]) == 1
    pay = (market["div"] + timedelta(days=14)).isoformat()
    r = client.post(f"{url}/actions/apply", json={"items": [{"id": div["id"], "day": pay, "withholding": 0}]}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["actions"]["items"] == [] and body["portfolio"]["summary"]["dividends"] == pytest.approx(6.0)
    entry = next(t for t in body["portfolio"]["transactions"] if t["kind"] == "dividend")
    assert entry["day"] == pay and entry["ticker"] == "AAA"
    # gone once added; a stale id is refused
    stale = client.post(f"{url}/actions/apply", json={"items": [{"id": div["id"]}]}, headers=h)
    assert stale.status_code == 422 and "no longer there" in stale.json()["detail"]
    back = client.post(f"{url}/actions/restore", json={}, headers=h).json()
    assert back["restored"] == 1 and [s["id"] for s in back["actions"]["items"]] == [late["id"]]
    # a manual split entry is validated
    bad = client.post(f"{url}/transactions", json={"kind": "split", "day": start, "ticker": "AAA", "quantity": 1},
                      headers=h)
    assert bad.status_code == 422 and "ratio" in bad.json()["detail"]


def test_paper_split_adjusts_open_orders(client, market):
    h = admin_headers(client)
    pid = client.post(BASE, json={"name": "P", "base_currency": "USD", "kind": "paper", "starting_cash": 50_000},
                      headers=h).json()["id"]
    url = f"{BASE}/{pid}"
    from app.db import SessionLocal
    from app.models import PaperOrder, PortfolioTransaction
    with SessionLocal() as db:                    # a paper buy from before the split (paper trades are always today)
        db.add(PortfolioTransaction(portfolio_id=pid, kind="deposit", day=market["split"] - timedelta(days=6),
                                    amount=1000, fee=0, currency="USD", note=""))
        db.add(PortfolioTransaction(portfolio_id=pid, kind="buy", day=market["split"] - timedelta(days=5), ticker="AAA",
                                    quantity=10, price=100, amount=None, fee=0, currency="USD", note=""))
        db.add(PaperOrder(portfolio_id=pid, side="sell", type="limit", ticker="AAA", quantity=10, price=500))
        db.commit()
    assert client.post(f"{url}/transactions", json={"kind": "split", "day": market["split"].isoformat(), "ticker": "AAA",
                                                    "quantity": 2}, headers=h).status_code == 409
    split = next(s for s in client.get(f"{url}/actions", headers=h).json()["items"] if s["kind"] == "split")
    r = client.post(f"{url}/actions/apply", json={"items": [{"id": split["id"]}]}, headers=h)
    assert r.status_code == 200, r.text
    (o,) = r.json()["portfolio"]["orders"]["open"]
    assert o["quantity"] == 20 and o["price"] == 250

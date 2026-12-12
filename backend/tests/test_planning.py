"""Account types and contribution room, rebalancing, dividend income and the combined overview."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import accounts, income, rebalance as rb  # noqa: E402
from app.portfolio.accounts import Flow  # noqa: E402

BASE = "/api/admin/portfolios"
D = date


def flow(day, amount, pid=1, currency="CAD"):
    return Flow(day, amount, amount, currency, pid)


# ---------- contribution room ----------
def test_tfsa_room_grows_each_year_and_restores_withdrawals():
    flows = [flow(D(2025, 2, 1), 5000), flow(D(2025, 6, 1), -2000), flow(D(2026, 3, 1), 4000)]
    r = accounts.room("tfsa", 10_000, D(2025, 1, 1), flows, D(2026, 12, 12))
    # 10,000 - 5,000 in 2025; Jan 1 2026: + 7,000 limit + 2,000 withdrawn in 2025; - 4,000
    assert r["room"] == pytest.approx(10_000)
    assert r["contributedThisYear"] == 4000 and r["withdrawnThisYear"] == 0
    assert r["nextYear"]["room"] == pytest.approx(17_000) and r["nextYear"]["known"] is False   # 2027 not in the table
    assert r["penalty"] is None

    over = accounts.room("tfsa", 1000, D(2026, 1, 1), [flow(D(2026, 5, 1), 3000)], D(2026, 12, 12))
    assert over["room"] == pytest.approx(-2000) and over["over"] == 2000 and over["penalty"] == pytest.approx(20)


def test_transfers_between_accounts_of_a_type_are_not_contributions():
    flows = [flow(D(2026, 4, 1), -6000, pid=1), flow(D(2026, 4, 3), 6000, pid=2),        # moved brokers
             flow(D(2026, 5, 1), 1000, pid=2)]
    r = accounts.room("tfsa", 7000, D(2026, 1, 1), flows, D(2026, 12, 1))
    assert r["room"] == pytest.approx(6000) and r["transfersIgnored"] == 1
    # taken out and put back into the same account: a new contribution (the withdrawal only comes back next year)
    same = accounts.room("tfsa", 7000, D(2026, 1, 1), [flow(D(2026, 4, 1), -6000), flow(D(2026, 4, 2), 6000)], D(2026, 12, 1))
    assert same["room"] == pytest.approx(1000) and same["transfersIgnored"] == 0
    assert same["nextYear"]["room"] == pytest.approx(1000 + 7000 + 6000)


def test_fhsa_carries_forward_at_most_one_year_and_caps_at_the_lifetime_limit():
    r = accounts.room("fhsa", 8000, D(2024, 1, 1), [], D(2026, 6, 1))
    assert r["room"] == pytest.approx(16_000)                     # 8,000 unused carries over once, not twice
    r = accounts.room("fhsa", 8000, D(2025, 1, 1), [flow(D(2025, 3, 1), 8000)], D(2026, 6, 1), lifetime=28_000)
    assert r["room"] == pytest.approx(4000) and r["lifetime"] == pytest.approx(36_000)   # 40,000 - 36,000


def test_rrsp_has_a_buffer_and_no_automatic_growth():
    r = accounts.room("rrsp", 10_000, D(2025, 3, 3), [flow(D(2025, 4, 1), 11_500), flow(D(2026, 2, 1), 1000)], D(2026, 12, 1))
    assert r["room"] == pytest.approx(-2500) and r["penalty"] == pytest.approx(5)          # 1% of 500 over the buffer
    assert r["nextYear"] is None


# ---------- rebalancing ----------
def lines():
    return [rb.Line("AAA", "CAD", 100, 50.0, 1.0),           # 5,000
            rb.Line("BBB", "CAD", 10, 300.0, 1.0),           # 3,000
            rb.Line("ZZZ", "CAD", 10, 100.0, 1.0)]           # 1,000, no target: left alone


def test_cash_only_rebalance_buys_whole_shares_without_selling():
    out = rb.plan(lines(), {"CAD": 1000.0}, "CAD", {"AAA": 0.4, "BBB": 0.4, "CCC": 0.1}, new_cash=2000)
    rows = {r["ticker"]: r for r in out["rows"]}
    assert out["total"] == 10_000 and out["totalAfter"] == 12_000
    assert rows["AAA"]["weight"] == pytest.approx(0.5) and rows["AAA"]["drift"] == pytest.approx(0.1)
    assert rows["AAA"]["flagged"] and rows["AAA"]["trade"] == 0                 # over target, never sold here
    assert rows["BBB"]["trade"] > 0 and rows["ZZZ"]["target"] is None and rows["ZZZ"]["trade"] == 0
    assert "CCC" in "".join(out["warnings"])                                    # no price: left out
    assert all(float(r["trade"]).is_integer() for r in out["rows"])
    assert out["cash"]["after"] >= -1e-9 and out["bought"] <= 3000 + 1e-9
    assert out["sold"] == 0
    # nothing above the cash target: no buys, and a warning that says why
    none = rb.plan(lines(), {"CAD": 1000.0}, "CAD", {"BBB": 0.5, rb.CASH: 0.1})
    assert none["bought"] == 0 and "no cash above the cash target" in none["warnings"][0]


def test_full_rebalance_sells_to_fund_buys():
    out = rb.plan(lines(), {"CAD": 1000.0}, "CAD", {"AAA": 0.3, "BBB": 0.5, rb.CASH: 0.05}, mode="full", whole=False)
    rows = {r["ticker"]: r for r in out["rows"]}
    assert rows["AAA"]["trade"] == pytest.approx(-40)                            # 5,000 -> 3,000
    assert rows["BBB"]["afterWeight"] == pytest.approx(0.5)
    assert out["cash"]["afterWeight"] == pytest.approx(0.05 + 0.05)             # ZZZ's 10% stays; cash gets the rest
    assert out["sold"] == pytest.approx(2000)


def test_rebalance_says_how_much_to_convert_for_buys_in_the_other_currency():
    ls = [rb.Line("SPY", "USD", 0, 500.0, 1.4)]
    out = rb.plan(ls, {"CAD": 7000.0, "USD": 1400.0}, "CAD", {"SPY": 0.9})
    (spy,) = out["rows"]
    assert spy["trade"] == 11                    # goal 7,560 CAD = 10.8 shares at 700: the nearest whole number
    assert out["convert"] == [{"currency": "USD", "amount": pytest.approx(5500 - 1000)}]


# ---------- dividend income ----------
def divs(pairs):
    return pd.Series([a for _, a in pairs], index=pd.DatetimeIndex([pd.Timestamp(d) for d, _ in pairs]))


def test_schedule_from_quarterly_dividends_leaves_out_specials():
    today = D(2026, 12, 12)
    s = income.schedule(divs([(D(2026, 1, 10), 0.5), (D(2026, 4, 10), 0.5), (D(2026, 6, 1), 3.0),
                              (D(2026, 7, 10), 0.55), (D(2026, 10, 10), 0.55)]), today)
    assert s["frequency"] == 4 and s["amount"] == 0.55 and s["annual"] == pytest.approx(2.2) and s["specials"] == 1
    assert len(s["upcoming"]) == 4 and s["upcoming"][0] > today
    # stopped paying: nothing expected
    assert income.schedule(divs([(D(2025, 1, 10), 0.5), (D(2025, 4, 10), 0.5)]), today) is None
    assert income.schedule(pd.Series(dtype=float), today) is None


def test_forecast_with_withholding_and_yields():
    today = D(2026, 12, 12)
    s = income.schedule(divs([(D(2026, m, 5), 0.1) for m in range(1, 13)]), today)
    assert s["frequency"] == 12
    h = [{"ticker": "MMM", "currency": "USD", "quantity": 100, "fx": 1.4, "costBase": 2800, "marketValueBase": 3500,
          "withholding": 0.15},
         {"ticker": "NOP", "currency": "CAD", "quantity": 10, "fx": 1.0, "costBase": 500, "marketValueBase": 500}]
    out = income.forecast(h, {"MMM": s, "NOP": None}, today)
    assert out["annual"] == pytest.approx(100 * 1.2 * 1.4) and out["annualNet"] == pytest.approx(out["annual"] * 0.85)
    mmm = out["rows"][0]
    assert mmm["yieldOnCost"] == pytest.approx(168 / 2800) and mmm["currentYield"] == pytest.approx(168 / 3500)
    assert out["yieldOnCost"] == pytest.approx(168 / 3300)
    assert sum(m["gross"] for m in out["months"]) == pytest.approx(out["annual"])
    assert len(out["payments"]) == 12
    # treaty-exempt accounts keep it all
    assert income.withholding("USD", accounts.TYPES["rrsp"]["usWithholding"]) == 0


# ---------- API ----------
@pytest.fixture()
def market():
    idx = pd.bdate_range(end=pd.offsets.BDay().rollback(pd.Timestamp.today().normalize()), periods=600, name="Date")
    today = date.today()
    quarterly = [today - timedelta(days=d) for d in (20, 111, 202, 293, 384)]
    ev = pd.DataFrame({"Dividends": [0.5] * len(quarterly), "Splits": [0.0] * len(quarterly)},
                      index=pd.DatetimeIndex([pd.Timestamp(d) for d in quarterly]))
    provider = FakeProvider({"USDCAD=X": pd.DataFrame({"Close": np.full(len(idx), 1.35)}, index=idx)},
                            actions={"AAA.TO": ev, "SPY": ev})
    set_provider(provider)
    yield idx
    set_provider(None)


def test_accounts_room_targets_income_and_overview_api(client, market):
    h = admin_headers(client)
    today = date.today()
    tfsa = client.post(BASE, json={"name": "TFSA", "base_currency": "CAD", "account_type": "tfsa"}, headers=h).json()
    assert tfsa["accountType"] == "tfsa" and tfsa["accountLabel"] == "TFSA" and tfsa["taxable"] is False
    old = client.post(BASE, json={"name": "Old", "base_currency": "USD", "taxable": False}, headers=h).json()
    assert old["accountType"] == "registered"
    assert client.patch(f"{BASE}/{old['id']}", json={"account_type": "rrsp"}, headers=h).json()["taxable"] is False
    assert client.patch(f"{BASE}/{old['id']}", json={"taxable": False}, headers=h).json()["accountType"] == "rrsp"
    assert client.patch(f"{BASE}/{old['id']}", json={"account_type": "nope"}, headers=h).status_code == 422
    cash = client.post(BASE, json={"name": "Cash", "base_currency": "CAD"}, headers=h).json()
    assert cash["accountType"] == "taxable" and cash["taxable"] is True
    paper = client.post(BASE, json={"name": "P", "base_currency": "USD", "kind": "paper", "starting_cash": 5000}, headers=h).json()
    assert client.patch(f"{BASE}/{paper['id']}", json={"account_type": "tfsa"}, headers=h).status_code == 409

    t = f"{BASE}/{tfsa['id']}"
    d0 = market[-200].date().isoformat()
    for e in ({"kind": "deposit", "day": d0, "amount": 10_000},
              {"kind": "buy", "day": d0, "ticker": "AAA.TO", "quantity": 50, "price": 100},
              {"kind": "dividend", "day": market[-30].date().isoformat(), "ticker": "AAA.TO", "amount": 25}):
        r = client.post(f"{t}/transactions", json=e, headers=h)
        assert r.status_code == 201, r.text
    u = f"{BASE}/{old['id']}"
    assert client.post(f"{u}/transactions", json={"kind": "deposit", "day": d0, "amount": 3000}, headers=h).status_code == 201
    assert client.post(f"{u}/transactions", json={"kind": "buy", "day": d0, "ticker": "SPY", "quantity": 4, "price": 100},
                       headers=h).status_code == 201

    # contribution room
    room = client.get("/api/admin/contribution-room", headers=h).json()
    by = {r["type"]: r for r in room}
    assert set(by) == {"tfsa", "rrsp"} and by["tfsa"]["set"] is False and by["tfsa"]["room"] is None
    as_of = date.fromisoformat(d0) - timedelta(days=1)
    room = client.put("/api/admin/contribution-room/tfsa", json={"amount": 20_000, "as_of": as_of.isoformat()}, headers=h)
    assert room.status_code == 200, room.text
    tf = next(r for r in room.json() if r["type"] == "tfsa")
    years = today.year - as_of.year
    assert tf["set"] and tf["room"] == pytest.approx(20_000 - 10_000 + 7000 * years)
    assert client.put("/api/admin/contribution-room/resp", json={"amount": 1, "as_of": d0}, headers=h).status_code == 422
    future = (today + timedelta(days=3)).isoformat()
    assert client.put("/api/admin/contribution-room/rrsp", json={"amount": 1, "as_of": future}, headers=h).status_code == 422

    # targets and rebalancing
    assert client.get(f"{t}/rebalance", headers=h).json()["hasTargets"] is False
    bad = client.put(f"{t}/targets", json={"targets": [{"ticker": "AAA.TO", "weight": 0.8}, {"ticker": "XIU.TO", "weight": 0.3}]},
                     headers=h)
    assert bad.status_code == 422 and "100%" in bad.json()["detail"]
    ok = client.put(f"{t}/targets", json={"targets": [{"ticker": "aaa.to", "weight": 0.5}, {"ticker": "XIU.TO", "weight": 0.4}],
                                          "cash": 0.05, "band": 0.03}, headers=h)
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"targets": [{"ticker": "AAA.TO", "weight": 0.5}, {"ticker": "XIU.TO", "weight": 0.4}],
                         "cash": 0.05, "band": 0.03}
    plan = client.get(f"{t}/rebalance?mode=full", headers=h).json()
    rows = {r["ticker"]: r for r in plan["rows"]}
    assert plan["hasTargets"] and rows["XIU.TO"]["quantity"] == 0 and rows["XIU.TO"]["trade"] > 0
    assert plan["cash"]["after"] >= -0.01
    assert client.get(f"{t}/rebalance?new_cash=1000", headers=h).json()["newCash"] == 1000

    # income
    inc = client.get(f"{t}/income", headers=h).json()
    (row,) = [r for r in inc["rows"] if r["ticker"] == "AAA.TO"]
    assert row["frequency"] == 4 and row["annual"] == pytest.approx(50 * 0.5 * 4) and row["withholding"] == 0
    assert inc["receivedLastYear"] == pytest.approx(25) and len(inc["received"]) == 24 and len(inc["months"]) == 13
    us = client.get(f"{u}/income", headers=h).json()
    assert us["rows"][0]["withholding"] == 0             # SPY in an RRSP: treaty-exempt

    # every portfolio together
    ov = client.get("/api/admin/overview", headers=h)
    assert ov.status_code == 200, ov.text
    ov = ov.json()
    names = {p["name"] for p in ov["portfolios"]}
    assert names == {"TFSA", "Old"}                       # empty ones and paper left out
    tf_value = next(p["value"] for p in ov["portfolios"] if p["name"] == "TFSA")
    old_value = next(p["value"] for p in ov["portfolios"] if p["name"] == "Old")
    assert ov["summary"]["totalValue"] == pytest.approx(tf_value + old_value)
    assert {t["type"] for t in ov["byAccountType"]} == {"tfsa", "rrsp"}
    assert ov["summary"]["netDeposits"] == pytest.approx(10_000 + 3000 * 1.35)
    assert ov["history"][-1]["netDeposits"] == pytest.approx(10_000 + 3000 * 1.35)
    assert ov["history"][-1]["value"] == pytest.approx(ov["summary"]["totalValue"], rel=0.05)
    assert {m["ticker"] for m in ov["holdings"]} == {"AAA.TO", "SPY"}
    assert ov["income"]["annual"] == pytest.approx(100 + 4 * 0.5 * 4 * 1.35)
    assert {r["type"] for r in ov["room"]} == {"tfsa", "rrsp"}
    usd = client.get("/api/admin/overview?currency=USD&include_paper=true", headers=h).json()
    assert {p["name"] for p in usd["portfolios"]} == {"TFSA", "Old", "P"}
    assert usd["summary"]["netDeposits"] == pytest.approx(10_000 / 1.35 + 3000 + 5000)

    # the tax report still leaves registered accounts out
    tr = client.get("/api/admin/tax-report", headers=h).json()
    assert {p["name"]: p["taxable"] for p in tr["portfolios"]} == {"TFSA": False, "Old": False, "Cash": True}

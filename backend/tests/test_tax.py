"""Capital gains report: pooled ACB in CAD, superficial losses, dividends."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import tax  # noqa: E402
from app.portfolio.engine import Tx  # noqa: E402

RATE = {date(2025, 3, 3): 1.40, date(2025, 6, 2): 1.30}


def to_cad(currency, day):
    return 1.0 if currency == "CAD" else RATE.get(day, 1.35)


_ids = iter(range(1, 10_000))


def e(kind, day, ticker=None, q=None, price=None, fee=0.0, amount=None, currency=None, pid=1, taxable=True):
    cur = currency or ("CAD" if ticker and ticker.endswith(".TO") else "USD" if ticker else "CAD")
    return tax.Entry(Tx(kind=kind, day=day, currency=cur, ticker=ticker, quantity=q, price=price, amount=amount,
                        fee=fee, id=next(_ids)), pid, f"P{pid}", taxable)


def test_pooled_acb_across_taxable_accounts():
    entries = [
        e("buy", date(2025, 1, 6), "RY.TO", 100, 100, fee=10, pid=1),            # ACB 10,010
        e("buy", date(2025, 2, 3), "RY.TO", 100, 120, fee=10, pid=2),            # pool 200 sh, ACB 22,020
        e("buy", date(2025, 2, 4), "RY.TO", 500, 50, pid=3, taxable=False),      # TFSA: not in the pool
        e("sell", date(2025, 4, 1), "RY.TO", 50, 130, fee=10, pid=1),
        e("sell", date(2025, 5, 1), "RY.TO", 500, 60, pid=3, taxable=False),
        e("dividend", date(2025, 4, 15), "RY.TO", amount=40, pid=1),
        e("dividend", date(2025, 4, 15), "RY.TO", amount=99, pid=3, taxable=False),
    ]
    r = tax.report(entries, 2025, to_cad)
    (s,) = r["sales"]
    assert s["acb"] == pytest.approx(22_020 / 4) and s["proceeds"] == 6500 and s["outlays"] == 10
    assert s["gain"] == pytest.approx(6500 - 10 - 5505) and s["denied"] == 0
    assert r["totals"]["net"] == pytest.approx(985) and r["totals"]["taxable"] == pytest.approx(492.5)
    assert r["dividends"] == [{"ticker": "RY.TO", "currency": "CAD", "canadian": True, "amount": 40,
                               "amountCad": 40, "payments": 1}]
    (h,) = r["holdings"]
    assert h["quantity"] == 150 and h["acb"] == pytest.approx(22_020 * 0.75)


def test_us_stock_in_cad_at_each_days_rate():
    entries = [e("buy", date(2025, 3, 3), "AAPL", 10, 100, fee=5),           # (1000+5) x 1.40 = 1,407
               e("sell", date(2025, 6, 2), "AAPL", 10, 110, fee=5),          # 1100 x 1.30 = 1,430; fee 6.5
               e("dividend", date(2025, 4, 1), "AAPL", amount=2.5, currency="USD")]
    r = tax.report(entries, 2025, to_cad)
    s = r["sales"][0]
    assert (s["acb"], s["proceeds"], s["outlays"]) == pytest.approx((1407, 1430, 6.5))
    assert s["gain"] == pytest.approx(16.5) and s["rate"] == 1.30
    assert r["dividendTotals"]["foreignCad"] == pytest.approx(2.5 * 1.35) and r["dividends"][0]["canadian"] is False


def test_superficial_loss_is_added_to_the_shares_bought_back():
    entries = [e("buy", date(2025, 1, 6), "XYZ.TO", 100, 50),            # 5,000
               e("sell", date(2025, 3, 3), "XYZ.TO", 100, 40),           # loss 1,000
               e("buy", date(2025, 3, 20), "XYZ.TO", 60, 42),            # within 30 days, held after: 60 of 100
               e("sell", date(2026, 1, 15), "XYZ.TO", 60, 45)]
    r = tax.report(entries, 2025, to_cad)
    s = r["sales"][0]
    assert s["gain"] == pytest.approx(-1000) and s["denied"] == pytest.approx(600)
    assert s["reported"] == pytest.approx(-400) and s["deniedAddedToCost"] == pytest.approx(600)
    assert r["totals"]["netLoss"] == pytest.approx(400) and r["totals"]["taxable"] == 0
    assert r["holdings"][0]["acb"] == pytest.approx(60 * 42 + 600)            # at the end of 2025
    nxt = tax.report(entries, 2026, to_cad)["sales"][0]
    assert nxt["acb"] == pytest.approx(60 * 42 + 600) and nxt["reported"] == pytest.approx(2700 - 3120)
    assert tax.report(entries, 2026, to_cad)["years"] == [2026, 2025]


def test_superficial_loss_bought_back_in_a_registered_account_is_lost():
    entries = [e("buy", date(2025, 1, 6), "XYZ.TO", 100, 50),
               e("sell", date(2025, 3, 3), "XYZ.TO", 100, 40),
               e("buy", date(2025, 3, 10), "XYZ.TO", 100, 41, pid=2, taxable=False)]
    s = tax.report(entries, 2025, to_cad)["sales"][0]
    assert s["denied"] == pytest.approx(1000) and s["deniedAddedToCost"] == 0 and s["reported"] == pytest.approx(0)


def test_no_superficial_loss_when_sold_again_within_the_window():
    entries = [e("buy", date(2025, 1, 6), "XYZ.TO", 100, 50),
               e("sell", date(2025, 3, 3), "XYZ.TO", 100, 40),
               e("buy", date(2025, 3, 5), "XYZ.TO", 100, 41),
               e("sell", date(2025, 3, 20), "XYZ.TO", 100, 43)]           # nothing held 30 days after
    sales = tax.report(entries, 2025, to_cad)["sales"]
    assert sales[0]["denied"] == 0 and sales[0]["reported"] == pytest.approx(-1000)


def flat(close, days=400):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    v = np.full(days, close)
    return pd.DataFrame({"Close": v, "Open": v, "High": v, "Low": v, "Volume": np.full(days, 1e6)}, index=idx)


def test_tax_report_api(client):
    set_provider(FakeProvider(frames={"USDCAD=X": flat(1.35, 2600), "RY.TO": flat(130.0)}))
    try:
        h = admin_headers(client)
        P = "/api/admin/portfolios"
        a = client.post(P, json={"name": "Cash account", "base_currency": "CAD"}, headers=h).json()["id"]
        b = client.post(P, json={"name": "TFSA", "base_currency": "CAD", "taxable": False}, headers=h).json()
        assert b["taxable"] is False
        year = date.today().year
        d1, d2 = date(year, 1, 5).isoformat(), date(year, 1, 6).isoformat()
        for pid in (a, b["id"]):
            client.post(f"{P}/{pid}/transactions", json={"kind": "buy", "day": d1, "ticker": "RY.TO", "quantity": 10,
                                                         "price": 100, "fee": 0}, headers=h)
            r = client.post(f"{P}/{pid}/transactions", json={"kind": "sell", "day": d2, "ticker": "RY.TO",
                                                             "quantity": 10, "price": 110, "fee": 0}, headers=h)
            assert r.status_code == 201, r.text
        r = client.get(f"/api/admin/tax-report?year={year}", headers=h).json()
        assert len(r["sales"]) == 1 and r["totals"]["net"] == pytest.approx(100)
        assert [p["taxable"] for p in r["portfolios"]] == [True, False]

        assert client.patch(f"{P}/{b['id']}", json={"taxable": True}, headers=h).json()["taxable"] is True
        assert client.get(f"/api/admin/tax-report?year={year}", headers=h).json()["totals"]["net"] == pytest.approx(200)

        csv = client.get(f"/api/admin/tax-report/export.csv?year={year}", headers=h)
        assert csv.status_code == 200 and f"capital-gains-{year}.csv" in csv.headers["content-disposition"]
        lines = csv.text.strip().splitlines()
        assert lines[0].startswith("Date sold,Stock") and len(lines) == 1 + 2 + 3
    finally:
        set_provider(None)

"""Paper limit and stop orders, price alerts and notifications, on synthetic prices."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.alerts import rules  # noqa: E402
from app.marketdata import FakeProvider, set_provider  # noqa: E402

P = "/api/admin/portfolios"
A = "/api/admin/alerts"


def frame(*closes, days=300):
    """Prices ending today: flat at the first close, then the given closes (the last is the live price)."""
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    values = [closes[0]] * (days - len(closes)) + list(closes)
    return pd.DataFrame({"Close": values, "Open": values, "High": values, "Low": values,
                         "Volume": np.full(days, 1e6)}, index=idx)


@pytest.fixture(autouse=True)
def fake_market():
    provider = FakeProvider(frames={"USDCAD=X": frame(1.35, days=2600), "AAA": frame(100.0), "RY.TO": frame(50.0)})
    set_provider(provider)
    yield provider
    set_provider(None)


def price(provider, ticker, *closes):
    provider.frames[ticker] = frame(*closes)


def test_rules():
    assert rules.order_triggered("buy", "limit", 100, 99.5) and not rules.order_triggered("buy", "limit", 100, 100.5)
    assert rules.order_triggered("sell", "limit", 100, 100) and not rules.order_triggered("sell", "limit", 100, 99)
    assert rules.order_triggered("buy", "stop", 100, 101) and not rules.order_triggered("buy", "stop", 100, 99)
    assert rules.order_triggered("sell", "stop", 100, 95) and not rules.order_triggered("sell", "stop", 100, 105)
    today = date(2026, 12, 11)
    assert rules.alert_check("above", 100, True, 101, None, None, today) == (True, False)
    assert rules.alert_check("above", 100, False, 102, None, None, today) == (False, False)   # still above: no repeat
    assert rules.alert_check("above", 100, False, 99, None, None, today) == (False, True)     # back below: re-armed
    assert rules.alert_check("below", 100, True, 99, None, None, today) == (True, False)
    assert rules.alert_check("move", 5, True, 10, -0.06, None, today) == (True, True)
    assert rules.alert_check("move", 5, True, 10, -0.06, today, today) == (False, True)       # once a day
    assert rules.alert_check("move", 5, True, 10, 0.04, None, today) == (False, True)


def paper(client, h, cash=10_000):
    return client.post(P, json={"name": "Paper", "base_currency": "USD", "kind": "paper", "starting_cash": cash},
                       headers=h).json()["id"]


def test_limit_and_stop_orders_fill_in_the_background(client, fake_market):
    h = admin_headers(client)
    pid = paper(client, h)
    r = client.post(f"{P}/{pid}/orders", json={"side": "buy", "type": "limit", "ticker": "aaa", "quantity": 10, "price": 95},
                    headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["order"]["status"] == "open" and "at or below" in body["order"]["description"]
    assert [o["ticker"] for o in body["orders"]["open"]] == ["AAA"] and body["holdings"] == []

    check = client.post(f"{A}/check", headers=h).json()
    assert check["orders"] == 1 and check["filled"] == 0          # still at 100

    price(fake_market, "AAA", 100.0, 94.0)
    check = client.post(f"{A}/check", headers=h).json()
    assert check["filled"] == 1 and check["notifications"] == 1
    d = client.get(f"{P}/{pid}", headers=h).json()
    assert d["orders"]["open"] == [] and d["orders"]["recent"][0]["status"] == "filled"
    assert d["orders"]["recent"][0]["fillPrice"] == 94.0
    assert d["holdings"][0]["quantity"] == 10 and d["transactions"][0]["price"] == 94.0
    assert "Limit order" in d["transactions"][0]["note"]

    # A protective stop: sells when the price falls to it
    client.post(f"{P}/{pid}/orders", json={"side": "sell", "type": "stop", "ticker": "AAA", "quantity": 10, "price": 90}, headers=h)
    over = client.post(f"{P}/{pid}/orders", json={"side": "sell", "type": "limit", "ticker": "AAA", "quantity": 1, "price": 120},
                       headers=h)
    assert over.status_code == 422 and "already in open sell orders" in over.json()["detail"]
    price(fake_market, "AAA", 94.0, 88.0)
    assert client.post(f"{A}/check", headers=h).json()["filled"] == 1
    d = client.get(f"{P}/{pid}", headers=h).json()
    assert d["holdings"] == [] and d["transactions"][0]["kind"] == "sell"

    n = client.get("/api/admin/notifications", headers=h).json()
    assert n["unread"] == 2 and n["items"][0]["title"].startswith("Sold 10 AAA at US$88.00")
    assert n["items"][0]["link"] == f"/admin/portfolios/{pid}"
    assert client.post("/api/admin/notifications/read", json={}, headers=h).json()["unread"] == 0


def test_order_already_met_fills_at_once_and_rejections(client, fake_market):
    h = admin_headers(client)
    pid = paper(client, h, cash=1_000)
    r = client.post(f"{P}/{pid}/orders", json={"side": "buy", "type": "limit", "ticker": "AAA", "quantity": 5, "price": 105},
                    headers=h).json()
    assert r["order"]["status"] == "filled" and r["holdings"][0]["quantity"] == 5   # 100 is below the limit: fills now

    # Not enough cash when it triggers: rejected, with the reason
    client.post(f"{P}/{pid}/orders", json={"side": "buy", "type": "stop", "ticker": "AAA", "quantity": 8, "price": 110}, headers=h)
    price(fake_market, "AAA", 100.0, 111.0)
    check = client.post(f"{A}/check", headers=h).json()
    assert check["rejected"] == 1
    rec = client.get(f"{P}/{pid}", headers=h).json()["orders"]["recent"][0]
    assert rec["status"] == "rejected" and "Not enough" in rec["message"]

    bad = [
        ({"side": "buy", "type": "limit", "ticker": "AAA", "quantity": 1, "price": 1}, 422),          # far from the market
        ({"side": "sell", "type": "limit", "ticker": "RY.TO", "quantity": 1, "price": 50}, 422),      # not held
        ({"side": "buy", "type": "limit", "ticker": "AAA.L", "quantity": 1, "price": 100}, 422),      # not US or Canada
        ({"side": "buy", "type": "limit", "ticker": "AAA", "quantity": 1, "price": 100,
          "expires_on": (date.today() - timedelta(days=1)).isoformat()}, 422),
    ]
    for payload, code in bad:
        assert client.post(f"{P}/{pid}/orders", json=payload, headers=h).status_code == code, payload
    tracked = client.post(P, json={"name": "Real", "base_currency": "USD"}, headers=h).json()["id"]
    assert client.post(f"{P}/{tracked}/orders", json=bad[0][0], headers=h).status_code == 409


def test_orders_expire_and_cancel(client, fake_market):
    h = admin_headers(client)
    pid = paper(client, h)
    o = client.post(f"{P}/{pid}/orders", json={"side": "buy", "type": "limit", "ticker": "AAA", "quantity": 1, "price": 90,
                                               "expires_on": date.today().isoformat()}, headers=h).json()["order"]
    keep = client.post(f"{P}/{pid}/orders", json={"side": "buy", "type": "limit", "ticker": "AAA", "quantity": 1, "price": 80},
                       headers=h).json()["order"]
    from app.db import SessionLocal
    from app.models import PaperOrder
    db = SessionLocal()
    db.get(PaperOrder, o["id"]).expires_on = date.today() - timedelta(days=1)     # it's tomorrow now
    db.commit()
    db.close()
    assert client.post(f"{A}/check", headers=h).json()["expired"] == 1
    d = client.delete(f"{P}/{pid}/orders/{keep['id']}", headers=h).json()
    assert d["orders"]["open"] == [] and {o["status"] for o in d["orders"]["recent"]} == {"expired", "cancelled"}
    assert client.delete(f"{P}/{pid}/orders/{keep['id']}", headers=h).status_code == 409


def test_alerts_fire_rearm_and_switch_off(client, fake_market):
    h = admin_headers(client)
    a = client.post(A, json={"ticker": "aaa", "kind": "above", "threshold": 110, "repeat": True, "note": "Breakout"}, headers=h)
    assert a.status_code == 201, a.text
    a = a.json()
    assert a["ticker"] == "AAA" and a["armed"] and a["lastPrice"] == 100
    once = client.post(A, json={"ticker": "AAA", "kind": "below", "threshold": 90}, headers=h).json()
    move = client.post(A, json={"ticker": "RY.TO", "kind": "move", "threshold": 3}, headers=h).json()
    assert client.post(A, json={"ticker": "AAA", "kind": "move", "threshold": 300}, headers=h).status_code == 422
    already = client.post(A, json={"ticker": "AAA", "kind": "below", "threshold": 120}, headers=h).json()
    assert not already["armed"]                               # already below: waits for a cross

    assert client.post(f"{A}/check", headers=h).json()["fired"] == 0
    price(fake_market, "AAA", 100.0, 112.0)
    price(fake_market, "RY.TO", 50.0, 52.0)                   # +4% on the day
    r = client.post(f"{A}/check", headers=h).json()
    assert r["fired"] == 2 and r["alerts"] == 4
    items = client.get("/api/admin/notifications", headers=h).json()["items"]
    titles = [i["title"] for i in items]
    assert any(t.startswith("AAA is above US$110.00: US$112.00") for t in titles)
    assert any(t.startswith("RY.TO up 4.0% today, at $52.00") for t in titles)
    assert client.post(f"{A}/check", headers=h).json()["fired"] == 0       # no repeat while still above; move once a day

    price(fake_market, "AAA", 112.0, 105.0)                   # back below: re-arms; not below 90, so `once` waits
    client.post(f"{A}/check", headers=h)
    price(fake_market, "AAA", 105.0, 85.0)
    assert client.post(f"{A}/check", headers=h).json()["fired"] == 1       # the one-time "below 90"
    alerts = {x["id"]: x for x in client.get(A, headers=h).json()}
    assert not alerts[once["id"]]["active"] and alerts[once["id"]]["timesTriggered"] == 1
    assert alerts[a["id"]]["active"] and alerts[a["id"]]["armed"]
    assert alerts[move["id"]]["timesTriggered"] == 1

    r = client.patch(f"{A}/{once['id']}", json={"active": True, "threshold": 80}, headers=h).json()
    assert r["active"] and r["armed"] and r["threshold"] == 80
    assert client.delete(f"{A}/{once['id']}", headers=h).status_code == 204
    assert client.get(f"{A}/status", headers=h).json()["enabled"] is False   # off in tests


def test_alerts_require_admin(client):
    for path in (A, f"{A}/status", "/api/admin/notifications"):
        assert client.get(path).status_code == 401
    assert client.post(f"{A}/check").status_code == 401

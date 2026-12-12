"""The earnings and dividend calendar, the screener, the pre-trade check and the weekly digest."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app import digest, prefs  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.marketdata import FakeProvider, market_data, set_provider  # noqa: E402
from app.models import Notification  # noqa: E402
from app.portfolio import events  # noqa: E402

BASE = "/api/admin/portfolios"
TODAY = date.today()


def entry(qty=10.0, held=True, watched=False):
    return {"held": [{"id": 1, "name": "Main", "kind": "tracked", "quantity": qty}] if held else [], "quantity": qty if held else 0.0,
            "watched": watched}


def test_build_lists_earnings_and_announced_and_expected_ex_dates():
    today = date(2026, 12, 12)
    cal = {"earnings": [date(2026, 12, 20), date(2027, 6, 1)], "epsAverage": 1.25, "exDividend": date(2026, 12, 28),
           "dividendDate": date(2027, 1, 15)}
    sched = {"amount": 0.5, "label": "Quarterly", "upcoming": [date(2026, 12, 30), date(2027, 1, 25)]}
    evs = events.build({"AAA.TO": entry(), "SPY": entry(held=False, watched=True)},
                       {"AAA.TO": cal, "SPY": None}, {"AAA.TO": sched, "SPY": None}, today, 60)
    kinds = [(e["ticker"], e["kind"], e["day"], e["expected"]) for e in evs]
    # the projected Dec 30 date is the announced Dec 28 one; the June earnings are past the window
    assert kinds == [("AAA.TO", "earnings", "2026-12-20", False), ("AAA.TO", "exDividend", "2026-12-28", False),
                     ("AAA.TO", "exDividend", "2027-01-25", True)]
    ex = evs[1]
    assert ex["payDay"] == "2027-01-15" and ex["amount"] == pytest.approx(5.0) and ex["currency"] == "CAD"
    assert evs[0]["epsAverage"] == 1.25


@pytest.fixture()
def market():
    idx = pd.bdate_range(end=pd.offsets.BDay().rollback(pd.Timestamp.today().normalize()), periods=400, name="Date")
    rng = np.random.default_rng(3)
    up = 50 * np.exp(np.cumsum(0.001 + rng.normal(0, 0.01, len(idx))))
    frames = {"AAA.TO": pd.DataFrame({"Close": up}, index=idx),
              "USDCAD=X": pd.DataFrame({"Close": np.full(len(idx), 1.35)}, index=idx)}
    quarterly = [TODAY - timedelta(days=d) for d in (40, 131, 222, 313)]
    ev = pd.DataFrame({"Dividends": [0.5] * 4, "Splits": [0.0] * 4}, index=pd.DatetimeIndex([pd.Timestamp(d) for d in quarterly]))
    cals = {"AAA.TO": {"earnings": [TODAY + timedelta(days=3)], "epsAverage": 1.1, "exDividend": TODAY + timedelta(days=5)}}
    set_provider(FakeProvider(frames, actions={"AAA.TO": ev}, calendars=cals))
    yield idx
    set_provider(None)


def _portfolio(client, h, idx, account_type="taxable"):
    p = client.post(BASE, json={"name": "Main", "base_currency": "CAD", "account_type": account_type}, headers=h).json()
    d0 = idx[-300].date().isoformat()
    for e in ({"kind": "deposit", "day": d0, "amount": 20_000},
              {"kind": "buy", "day": d0, "ticker": "AAA.TO", "quantity": 100, "price": 50}):
        r = client.post(f"{BASE}/{p['id']}/transactions", json=e, headers=h)
        assert r.status_code == 201, r.text
    return p


def test_calendar_api_and_reminders(client, market):
    h = admin_headers(client)
    _portfolio(client, h, market)
    cal = client.get("/api/admin/calendar?days=30", headers=h)
    assert cal.status_code == 200, cal.text
    cal = cal.json()
    kinds = [(e["ticker"], e["kind"], e["expected"]) for e in cal["events"]]
    assert kinds[:2] == [("AAA.TO", "earnings", False), ("AAA.TO", "exDividend", False)]
    assert cal["events"][1]["amount"] == pytest.approx(100 * 0.5)
    (t,) = cal["tickers"]
    assert t["nextEarnings"] == (TODAY + timedelta(days=3)).isoformat()
    assert client.get("/api/admin/calendar/settings", headers=h).json() == {"remindDays": 0, "remindWatchlist": False}
    assert client.put("/api/admin/calendar/settings", json={"remindDays": 99}, headers=h).status_code == 422
    assert client.put("/api/admin/calendar/settings", json={"remindDays": 4}, headers=h).status_code == 200
    with SessionLocal() as db:
        md = market_data(db)
        assert events.remind(db, md, force=True) == 1          # earnings in 3 days; the ex-date is 5 days off
        assert events.remind(db, md, force=True) == 0          # once only
        (n,) = db.query(Notification).filter_by(kind="calendar").all()
        assert "AAA.TO" in n.title and "Held in Main" in n.body


def test_screener_api_and_saved_screens(client, market):
    h = admin_headers(client)
    _portfolio(client, h, market)
    out = client.get("/api/admin/market/screener", headers=h)
    assert out.status_code == 200, out.text
    out = out.json()
    row = next(r for r in out["rows"] if r["ticker"] == "AAA.TO")
    assert row["held"] == [{"id": 1, "name": "Main"}] and row["rsi"] is not None and row["vs200"] is not None
    assert row["currency"] == "CAD" and row["score"] is not None
    assert {p["key"] for p in out["presets"]} >= {"strong", "pullback"}
    saved = client.post("/api/admin/market/screener/saved",
                        json={"name": "Mine", "filters": {"scoreMin": 60, "above200": True, "rsiMax": None}, "sort": "r1y"},
                        headers=h)
    assert saved.status_code == 201, saved.text
    assert saved.json()["filters"] == {"scoreMin": 60, "above200": True}
    again = client.post("/api/admin/market/screener/saved", json={"name": "Mine", "filters": {}, "sort": "rsi", "desc": False},
                        headers=h).json()
    assert again["id"] == saved.json()["id"] and again["sort"] == "rsi"          # same name: replaced
    assert [s["name"] for s in client.get("/api/admin/market/screener", headers=h).json()["saved"]] == ["Mine"]
    assert client.delete(f"/api/admin/market/screener/saved/{again['id']}", headers=h).status_code == 204
    assert client.delete(f"/api/admin/market/screener/saved/{again['id']}", headers=h).status_code == 404


def test_what_if_compares_before_and_after(client, market):
    h = admin_headers(client)
    p = _portfolio(client, h, market)
    url = f"{BASE}/{p['id']}/what-if"
    r = client.post(url, json={"side": "buy", "ticker": "aaa.to", "quantity": 200, "price": 60}, headers=h)
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["trade"]["ticker"] == "AAA.TO"
    texts = " ".join(c["text"] for c in r["checks"])
    assert "earnings" in texts.lower() and "ex-dividend" in texts.lower()
    assert r["after"]["cash"] < r["before"]["cash"]
    # selling at a loss in a taxable account after buying within 30 days is flagged; more than held is refused
    client.post(f"{BASE}/{p['id']}/transactions",
                json={"kind": "buy", "day": (TODAY - timedelta(days=5)).isoformat(), "ticker": "AAA.TO", "quantity": 1, "price": 1e4},
                headers=h)
    sell = client.post(url, json={"side": "sell", "ticker": "AAA.TO", "quantity": 50, "price": 1}, headers=h).json()
    assert any("superficial" in c["text"].lower() for c in sell["checks"])
    assert client.post(url, json={"side": "sell", "ticker": "AAA.TO", "quantity": 5000}, headers=h).status_code == 422
    assert client.post(url, json={"side": "buy", "ticker": "AB CD", "quantity": 1}, headers=h).status_code == 422
    # nothing saved
    assert len(client.get(f"{BASE}/{p['id']}", headers=h).json()["transactions"]) == 3


def test_digest_build_render_and_schedule(client, market, monkeypatch):
    h = admin_headers(client)
    _portfolio(client, h, market, "tfsa")
    with SessionLocal() as db:
        db.add(Notification(kind="alert", title="AAA.TO crossed 60", body="", link=""))
        db.commit()
        d = digest.build(db, market_data(db))
        assert d["portfolios"][0]["name"] == "Main" and "weekChange" in d["summary"]
        assert [m["ticker"] for m in d["best"] + d["worst"]] == ["AAA.TO"]            # no stock both up and down
        assert [x["title"] for x in d["notifications"]] == ["AAA.TO crossed 60"]
        assert [e["kind"] for e in d["coming"]] == ["earnings", "exDividend"]
        assert any(x["ticker"] == "AAA.TO" for x in d["noStop"])
        subject, text, body = digest.render(d)
        assert subject.startswith("SYNTRO weekly") and "Coming up" in text and "AAA.TO reports earnings" in text
        assert "<html>" in body and "#0a2540" in body and "Alerts and orders this week" in body

        sent = []
        monkeypatch.setattr(digest, "digest_configured", lambda: True)
        monkeypatch.setattr(digest, "send_digest", lambda s, t, b, to: sent.append((s, to)) or True)
        md = market_data(db)
        monday = datetime(2026, 12, 14, 8, 0)
        assert digest.maybe_send(db, md, monday) is False                   # off by default
        prefs.put(db, digest.PREF_KEY, {**digest.DEFAULTS, "enabled": True, "to": "me@example.com"})
        assert digest.maybe_send(db, md, monday.replace(hour=6)) is False   # before the hour
        assert digest.maybe_send(db, md, monday + timedelta(days=1)) is False
        assert digest.maybe_send(db, md, monday) is True
        assert digest.maybe_send(db, md, monday.replace(hour=20)) is False  # once that day
        assert sent[0][1] == ["me@example.com"]
        assert prefs.get(db, digest.PREF_KEY, digest.DEFAULTS)["lastSent"] == "2026-12-14"

    s = client.get("/api/admin/digest/settings", headers=h).json()
    assert s["enabled"] and s["recipients"] == ["me@example.com"] and s["weekdays"][0] == "Monday"
    assert client.put("/api/admin/digest/settings", json={"enabled": True, "weekday": 4, "hour": 18, "to": "nope"},
                      headers=h).status_code == 422
    put = client.put("/api/admin/digest/settings", json={"enabled": True, "weekday": 4, "hour": 18, "to": "a@x.com, b@y.com"},
                     headers=h).json()
    assert put["recipients"] == ["a@x.com", "b@y.com"] and put["lastSent"] == "2026-12-14"
    prev = client.get("/api/admin/digest/preview", headers=h)
    assert prev.status_code == 200 and "text/html" in prev.headers["content-type"] and "SYNTRO WEEKLY" in prev.text
    monkeypatch.setattr(digest, "digest_configured", lambda: False)
    no = client.post("/api/admin/digest/send", headers=h)
    assert no.status_code == 422 and "SMTP_HOST" in no.json()["detail"]

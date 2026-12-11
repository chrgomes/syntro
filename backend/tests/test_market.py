"""Market dashboard API: watchlist, refresh, quotes and chart history, on offline synthetic data."""
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402

BASE = "/api/admin/market"


@pytest.fixture(autouse=True)
def fake_market():
    provider = FakeProvider()
    set_provider(provider)
    yield provider
    set_provider(None)


def test_market_requires_admin(client):
    for path in ("/watchlist", "/quotes?tickers=AAPL", "/history/AAPL"):
        assert client.get(BASE + path).status_code == 401, path
    assert client.post(BASE + "/watchlist", json={"ticker": "AAPL"}).status_code == 401
    assert client.post(BASE + "/refresh").status_code == 401


def test_watchlist_lifecycle(client):
    h = admin_headers(client)
    assert client.get(BASE + "/watchlist", headers=h).json()["items"] == []

    r = client.post(BASE + "/watchlist", json={"ticker": " msft ", "note": "Cloud margins"}, headers=h)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["ticker"] == "MSFT" and item["note"] == "Cloud margins"
    assert item["saved"]["days"] == 504 and len(item["spark"]) == 63   # two years saved, three months shown
    assert item["latestRun"] is None and item["trackRecord"] == {"scored": 0}

    assert client.post(BASE + "/watchlist", json={"ticker": "MSFT"}, headers=h).status_code == 409
    assert client.post(BASE + "/watchlist", json={"ticker": "BADX"}, headers=h).status_code == 404
    assert client.post(BASE + "/watchlist", json={"ticker": "no spaces"}, headers=h).status_code == 422

    r = client.patch(f"{BASE}/watchlist/{item['id']}", json={"note": "Watch Q3"}, headers=h)
    assert r.status_code == 200 and r.json()["note"] == "Watch Q3"

    body = client.get(BASE + "/watchlist", headers=h).json()
    assert [i["ticker"] for i in body["items"]] == ["MSFT"]
    assert [b["ticker"] for b in body["benchmarks"]] == ["SPY", "QQQ", "IWM"]

    assert client.delete(f"{BASE}/watchlist/{item['id']}", headers=h).status_code == 204
    assert client.get(BASE + "/watchlist", headers=h).json()["items"] == []
    assert client.delete(f"{BASE}/watchlist/{item['id']}", headers=h).status_code == 404


def test_watchlist_shows_latest_forecast(client):
    h = admin_headers(client)
    client.post(BASE + "/watchlist", json={"ticker": "NVDA"}, headers=h)
    run_id = client.get("/api/admin/predictor/live/NVDA", params={"market": "none"}, headers=h).json()["runId"]
    item = client.get(BASE + "/watchlist", headers=h).json()["items"][0]
    assert item["latestRun"]["id"] == run_id
    assert item["latestRun"]["model_version"]["version"] == "1.0.0"


def test_refresh_quotes_and_history(client, fake_market):
    h = admin_headers(client)
    client.post(BASE + "/watchlist", json={"ticker": "AAPL"}, headers=h)
    r = client.post(BASE + "/refresh", headers=h).json()
    assert sorted(r["refreshed"]) == ["AAPL", "IWM", "QQQ", "SPY"] and r["failed"] == []
    assert ("history", "AAPL", "1mo") in fake_market.calls        # two years already saved: short refresh
    assert ("history", "SPY", "2y") in fake_market.calls          # nothing saved yet: two years

    q = client.get(BASE + "/quotes", params={"tickers": "AAPL,spy,BADX"}, headers=h).json()
    assert sorted(x["ticker"] for x in q["quotes"]) == ["AAPL", "SPY"]
    assert q["failed"][0]["ticker"] == "BADX"

    chart = client.get(BASE + "/history/AAPL", params={"period": "6mo"}, headers=h).json()
    assert len(chart["points"]) == 126 and {"open", "high", "low", "close", "volume"} <= set(chart["points"][0])
    assert client.get(BASE + "/history/AAPL", params={"period": "7y"}, headers=h).status_code == 400

    fake_market.down = True                      # provider down: saved bars still draw the chart
    chart = client.get(BASE + "/history/AAPL", params={"period": "6mo"}, headers=h).json()
    assert chart["stale"] and chart["points"]
    r = client.post(BASE + "/refresh", headers=h).json()
    assert r["refreshed"] == [] and len(r["failed"]) == 4

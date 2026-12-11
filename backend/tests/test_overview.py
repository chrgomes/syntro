"""Market overview and the full stock page, on offline synthetic data."""
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.research import overview as market_overview  # noqa: E402
from app.research.universe import MEMBERS, SECTORS, STOCKS  # noqa: E402

BASE = "/api/admin/market"


@pytest.fixture(autouse=True)
def fake_market():
    provider = FakeProvider()
    set_provider(provider)
    market_overview._refreshed_at = None
    yield provider
    set_provider(None)
    market_overview._refreshed_at = None


def test_universe_is_consistent():
    tickers = [m.ticker for m in MEMBERS]
    assert len(tickers) == len(set(tickers))
    keys = {s.key for s in SECTORS}
    assert all(m.sector in keys for m in STOCKS)
    assert {m.region for m in STOCKS} == {"US", "CA"}
    assert all(m.ticker.endswith(".TO") == (m.region == "CA") for m in MEMBERS)


def test_overview_requires_admin(client):
    assert client.get(BASE + "/overview").status_code == 401
    assert client.post(BASE + "/overview/refresh").status_code == 401
    assert client.get(BASE + "/stock/AAPL").status_code == 401
    assert client.get(BASE + "/stock/AAPL/profile").status_code == 401


def test_overview_refresh_and_build(client, fake_market):
    h = admin_headers(client)
    client.post(BASE + "/watchlist", json={"ticker": "ZZZ"}, headers=h)      # not in the universe

    empty = client.get(BASE + "/overview", headers=h).json()
    assert empty["due"] is True and empty["refreshedAt"] is None
    assert "ZZZ" not in empty["missing"] and len(empty["missing"]) == len(MEMBERS)   # ZZZ was saved on add

    body = client.post(BASE + "/overview/refresh", headers=h).json()
    assert body["failed"] == [] and body["missing"] == [] and body["due"] is False
    rows = {r["ticker"]: r for r in body["rows"]}
    assert set(rows) == {m.ticker for m in MEMBERS} | {"ZZZ"}
    assert rows["ZZZ"]["watched"] and not rows["ZZZ"]["inUniverse"] and rows["ZZZ"]["name"] is None
    assert rows["SHOP.TO"]["region"] == "CA" and rows["SHOP.TO"]["currency"] == "CAD"
    assert rows["XLK"]["kind"] == "sector" and rows["XLK"]["sector"] == "tech"
    assert rows["SPY"]["kind"] == "index"
    assert len(rows["AAPL"]["spark"]) == market_overview.SPARK_DAYS
    assert set(rows["AAPL"]["returns"]) == {"1d", "1w", "1m", "3m", "ytd", "1y"}
    assert [s["key"] for s in body["sectors"]][:2] == ["tech", "comm"]

    # The 1-day return is the last close against the one before it
    closes = fake_market.history("AAPL", "2y")["Close"]   # what a first refresh fetches
    assert rows["AAPL"]["returns"]["1d"] == pytest.approx(closes.iloc[-1] / closes.iloc[-2] - 1)

    # Only overlapping refreshes are skipped: a later one fetches again
    calls = len(fake_market.calls)
    client.post(BASE + "/overview/refresh", headers=h)
    assert len(fake_market.calls) > calls


def test_overview_reports_failures(client, fake_market):
    h = admin_headers(client)
    fake_market.down = True
    body = client.post(BASE + "/overview/refresh", headers=h).json()
    assert len(body["failed"]) == len(MEMBERS) and body["rows"] == []


def test_stock_page(client, fake_market):
    h = admin_headers(client)
    r = client.get(BASE + "/stock/shop.to", headers=h)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["ticker"] == "SHOP.TO" and s["name"] == "Shopify" and s["currency"] == "CAD"
    assert s["sector"] == {"key": "tech", "label": "Technology"}
    assert s["saved"]["days"] == 504 and s["fetchError"] is None
    assert s["watch"] is None and s["portfolios"] == [] and s["latestRun"] is None
    assert s["stats"]["returns"]["1y"] is not None
    assert s["score"]["row"]["ticker"] == "SHOP.TO" and s["score"]["row"]["score"] is not None
    assert s["scoreHistory"] == []                       # the stock page doesn't save snapshots
    peers = [p["ticker"] for p in s["peers"]]
    assert peers[:2] == ["XLK", "XIT.TO"] and "AAPL" in peers and "SHOP.TO" not in peers

    # Saved prices are reused, not fetched again
    calls = len(fake_market.calls)
    client.get(BASE + "/stock/SHOP.TO", headers=h)
    assert len(fake_market.calls) == calls

    # Watched and held stocks say so
    item = client.post(BASE + "/watchlist", json={"ticker": "SHOP.TO", "note": "Margins"}, headers=h).json()
    pid = client.post("/api/admin/portfolios", json={"name": "Paper", "base_currency": "CAD", "kind": "paper",
                                                     "starting_cash": 10000}, headers=h).json()["id"]
    assert client.post(f"/api/admin/portfolios/{pid}/trade", json={"side": "buy", "ticker": "SHOP.TO", "quantity": 1},
                       headers=h).status_code in (200, 201)
    s = client.get(BASE + "/stock/SHOP.TO", headers=h).json()
    assert s["watch"]["id"] == item["id"] and s["watch"]["note"] == "Margins"
    assert s["portfolios"] == [{"id": pid, "name": "Paper", "kind": "paper"}]


def test_stock_page_outside_universe_and_errors(client, fake_market):
    h = admin_headers(client)
    s = client.get(BASE + "/stock/ZZZ", headers=h).json()
    assert s["name"] is None and s["sector"] is None and s["peers"] == [] and s["region"] == "US"
    assert client.get(BASE + "/stock/BADX", headers=h).status_code == 404
    assert client.get(BASE + "/stock/no%20way", headers=h).status_code == 400

    # The provider is down but prices are saved: carry on and say so
    fake_market.down = True
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.routers.market.STOCK_MIN_DAYS", 10_000)     # force a fetch attempt
        s = client.get(BASE + "/stock/ZZZ", headers=h).json()
    assert "unavailable" in s["fetchError"] and s["stats"] is not None
    assert client.get(BASE + "/stock/NEWX", headers=h).status_code == 502


def test_stock_profile(client):
    h = admin_headers(client)
    p = client.get(BASE + "/stock/RY.TO/profile", headers=h).json()
    assert p["currency"] == "CAD" and p["name"]
    assert client.get(BASE + "/stock/BADX/profile", headers=h).status_code == 404


def test_one_day_return_in_stats(client, fake_market):
    """market_stats gains a 1-day return; a longer gap still counts against the previous saved close."""
    idx = pd.bdate_range(end="2026-06-30", periods=40)
    frame = pd.DataFrame({"Close": [100.0] * 39 + [110.0]}, index=idx)
    fake_market.frames["FLAT"] = frame
    h = admin_headers(client)
    s = client.get(BASE + "/stock/FLAT", headers=h).json()
    assert s["stats"]["returns"]["1d"] == pytest.approx(0.10)

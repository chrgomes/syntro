"""Forecast the watchlist: the background batch."""
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.predictor import batch  # noqa: E402

BASE = "/api/admin/predictor"


@pytest.fixture(autouse=True)
def fake_market():
    set_provider(FakeProvider())
    yield
    batch.wait(60)
    set_provider(None)


def test_market_for():
    assert batch.market_for("SHOP.TO") == "^GSPTSE" and batch.market_for("AAPL") == "SPY"


def test_batch_forecasts_skips_repeats_and_reports_failures(client):
    h = admin_headers(client)
    assert client.post(f"{BASE}/batch").status_code == 401
    assert client.post(f"{BASE}/batch", headers=h).status_code == 400          # empty watchlist
    for t in ("AAA", "BBB.TO"):
        assert client.post("/api/admin/market/watchlist", json={"ticker": t}, headers=h).status_code == 201

    res = client.post(f"{BASE}/batch", headers=h)
    assert res.status_code == 202 and res.json()["started"]
    batch.wait(120)
    b = client.get(f"{BASE}/batch", headers=h).json()["batch"]
    assert not b["running"] and b["counts"]["saved"] == 2, b
    items = {i["ticker"]: i for i in b["items"]}
    assert items["BBB.TO"]["market"] == "^GSPTSE" and items["AAA"]["market"] == "SPY"
    assert items["AAA"]["direction"] in ("up", "down", "flat") and items["AAA"]["runId"]
    runs = client.get(f"{BASE}/runs", headers=h).json()
    assert runs["total"] == 2

    # Same closes again: nothing new is saved
    client.post(f"{BASE}/batch", headers=h)
    batch.wait(120)
    b = client.get(f"{BASE}/batch", headers=h).json()["batch"]
    assert b["counts"]["skipped"] == 2 and "Already forecast" in b["items"][0]["message"]
    assert client.get(f"{BASE}/runs", headers=h).json()["total"] == 2


def test_one_bad_stock_does_not_stop_the_batch(fresh_db):
    snapshot, started = batch.start(["BADX", "AAA"], None, background=False)
    assert started and not snapshot["running"]
    items = {i["ticker"]: i for i in snapshot["items"]}
    assert items["BADX"]["status"] == "failed" and items["AAA"]["status"] == "saved"

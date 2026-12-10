"""Admin Predictor API tests. Live market data is replaced with synthetic data, so no network is needed."""
from datetime import date, timedelta

import pandas as pd
import pytest

# test_api sets the test environment variables, so it must be imported before any app module
from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.predictor import engine  # noqa: E402

BASE = "/api/admin/predictor"


@pytest.fixture(autouse=True)
def fake_market():
    """Offline market data: the engine's synthetic stock for AAPL, its market for SPY."""
    stock, market = engine.synthetic_data()
    provider = FakeProvider({"AAPL": stock.drop(columns=["Sentiment"]), "SPY": market})
    set_provider(provider)
    yield provider
    set_provider(None)


def test_predictor_requires_admin(client):
    for path in ("/status", "/demo", "/runs", "/live/AAPL", "/quote/AAPL"):
        assert client.get(BASE + path).status_code == 401, path
    assert client.post(BASE + "/runs/check").status_code == 401


def test_demo_is_not_saved(client):
    h = admin_headers(client)
    r = client.get(BASE + "/demo", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["hasOhlc"] and body["patterns"] and "Candles" in body["groups"]
    assert client.get(BASE + "/runs", headers=h).json()["total"] == 0


def test_live_run_is_saved_reviewed_and_archived(client):
    h = admin_headers(client)
    r = client.get(BASE + "/live/aapl", params={"market": "SPY"}, headers=h)
    assert r.status_code == 200, r.text
    run_id = r.json()["runId"]
    assert r.json()["modelVersion"]["name"] == "next-day"

    from app.db import SessionLocal
    from app.models import PriceBar

    with SessionLocal() as db:   # prices used by the run were saved for later
        assert db.query(PriceBar).filter_by(ticker="AAPL").count() > 300
        assert db.query(PriceBar).filter_by(ticker="SPY").count() > 300

    runs = client.get(BASE + "/runs", headers=h).json()
    assert runs["total"] == 1 and runs["items"][0]["ticker"] == "AAPL"
    assert runs["items"][0]["review_status"] == "pending" and runs["trackRecord"] == {"scored": 0}
    assert runs["items"][0]["model_version"]["version"] == "1.0.0"

    detail = client.get(f"{BASE}/runs/{run_id}", headers=h).json()
    assert detail["result"]["forecast"]["models"] and detail["run"]["market"] == "SPY"
    assert detail["result"]["modelVersion"]["name"] == "next-day"

    r = client.patch(f"{BASE}/runs/{run_id}", json={"review_status": "reviewed", "notes": "Watch earnings"}, headers=h)
    assert r.status_code == 200 and r.json()["notes"] == "Watch earnings"
    assert client.patch(f"{BASE}/runs/{run_id}", json={"review_status": "approved"}, headers=h).status_code == 422

    # No delete: runs are permanent. Archive hides it from the default list only.
    assert client.delete(f"{BASE}/runs/{run_id}", headers=h).status_code == 405
    r = client.patch(f"{BASE}/runs/{run_id}", json={"archived": True}, headers=h)
    assert r.status_code == 200 and r.json()["archived_at"] is not None
    assert client.get(BASE + "/runs", headers=h).json()["total"] == 0
    assert client.get(BASE + "/runs", params={"archived": "archived"}, headers=h).json()["total"] == 1
    assert client.get(BASE + "/runs", params={"archived": "all"}, headers=h).json()["total"] == 1
    assert client.get(f"{BASE}/runs/{run_id}", headers=h).status_code == 200
    r = client.patch(f"{BASE}/runs/{run_id}", json={"archived": False}, headers=h)
    assert r.json()["archived_at"] is None


def test_saved_forecasts_cannot_be_changed_or_deleted(client):
    from app.db import SessionLocal
    from app.models import PermanentRecordError, PredictionRun

    h = admin_headers(client)
    run_id = client.get(BASE + "/live/AAPL", params={"market": "none"}, headers=h).json()["runId"]
    with SessionLocal() as db:
        run = db.get(PredictionRun, run_id)
        run.forecast_price += 1
        with pytest.raises(PermanentRecordError, match="forecast_price"):
            db.commit()
        db.rollback()

        run = db.get(PredictionRun, run_id)
        run.actual_close = 100.0          # first real close: allowed
        db.commit()
        run.actual_close = 101.0          # replacing it: not allowed
        with pytest.raises(PermanentRecordError, match="real close"):
            db.commit()
        db.rollback()

        db.delete(db.get(PredictionRun, run_id))
        with pytest.raises(PermanentRecordError, match="archive"):
            db.commit()


def test_model_versions_and_version_bump_guard(client, monkeypatch):
    from app.predictor import adapter

    h = admin_headers(client)
    client.get(BASE + "/live/AAPL", params={"market": "none"}, headers=h)
    versions = client.get(BASE + "/model-versions", headers=h).json()
    assert len(versions) == 1
    v = versions[0]
    assert (v["name"], v["version"], v["current"], v["runs"]) == ("next-day", "1.0.0", True, 1)
    assert v["settings"]["models"]["Ridge regression"]["alpha"] == 10.0
    assert client.get(BASE + "/runs", params={"model_version_id": v["id"]}, headers=h).json()["total"] == 1
    assert client.get(BASE + "/runs", params={"model_version_id": v["id"] + 1}, headers=h).json()["total"] == 0

    # Settings changed without a version bump: refuse to save
    predictor = adapter.get_predictor()
    changed = {**predictor.settings(), "minRows": 301}
    monkeypatch.setattr(type(predictor), "settings", lambda self: changed)
    r = client.get(BASE + "/live/AAPL", params={"market": "none"}, headers=h)
    assert r.status_code == 409 and "Bump its version" in r.json()["detail"]

    # With the bump, a second version is recorded and runs are kept apart
    monkeypatch.setattr(type(predictor), "version", "1.1.0")
    assert client.get(BASE + "/live/AAPL", params={"market": "none"}, headers=h).status_code == 200
    versions = client.get(BASE + "/model-versions", headers=h).json()
    assert [(x["version"], x["current"], x["runs"]) for x in versions] == [("1.1.0", True, 1), ("1.0.0", False, 1)]


def test_upload_run(client):
    h = admin_headers(client)
    stock, market = engine.synthetic_data()
    files = {
        "stock": ("stock.csv", stock.reset_index(names="Date").to_csv(index=False), "text/csv"),
        "market": ("spy.csv", market.reset_index(names="Date").to_csv(index=False), "text/csv"),
    }
    r = client.post(BASE + "/upload", files=files, headers=h)
    assert r.status_code == 200, r.text
    run = client.get(BASE + "/runs", headers=h).json()["items"][0]
    assert run["source"] == "upload" and run["label"] == "stock.csv"


def test_upload_rejects_bad_csv(client):
    h = admin_headers(client)
    r = client.post(BASE + "/upload", files={"stock": ("x.csv", "a,b\n1,2\n", "text/csv")}, headers=h)
    assert r.status_code == 400 and "missing column" in r.json()["detail"]


def test_check_actuals_scores_due_runs(client, fake_market):
    h = admin_headers(client)
    run_id = client.get(BASE + "/live/MSFT", params={"market": "none"}, headers=h).json()["runId"]

    # Pretend the forecast day was last week, then serve a "real" close for it
    from sqlalchemy import update

    from app.db import SessionLocal
    from app.models import PredictionRun

    with SessionLocal() as db:
        # A Core UPDATE skips the permanent-record guard on purpose: tests only
        target = date.today() - timedelta(days=7)
        db.execute(update(PredictionRun).where(PredictionRun.id == run_id).values(next_date=target))
        db.commit()
        last_close = db.get(PredictionRun, run_id).last_close

    fake_market.frames["MSFT"] = pd.DataFrame({"Close": [last_close * 1.01]}, index=[pd.Timestamp(target)])

    client.patch(f"{BASE}/runs/{run_id}", json={"archived": True}, headers=h)   # archived runs are still scored
    r = client.post(BASE + "/runs/check", headers=h).json()
    assert r["updated"] == 1
    runs = client.get(BASE + "/runs", params={"archived": "all"}, headers=h).json()
    assert runs["items"][0]["score"] is not None and runs["trackRecord"]["scored"] == 1
    # ...and stay in the track record even when the list hides them
    assert client.get(BASE + "/runs", headers=h).json()["trackRecord"]["scored"] == 1
    v = client.get(BASE + "/model-versions", headers=h).json()[0]
    assert v["trackRecord"]["scored"] == 1

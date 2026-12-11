"""Prediction Performance Lab: direction and confidence, scoring rules and the report."""
from datetime import date, datetime, timedelta

import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.db import SessionLocal  # noqa: E402
from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.models import PredictionRun  # noqa: E402
from app.predictor import lab, service  # noqa: E402
from app.predictor.adapter import NextDayPredictor, ensure_version  # noqa: E402

BASE = "/api/admin/predictor"
DAY = date(2026, 11, 2)


@pytest.fixture(autouse=True)
def fake_market():
    set_provider(FakeProvider())
    yield
    set_provider(None)


def _add(db, *, ticker="AAA", day=DAY, last=100.0, forecast=101.0, low=98.0, high=104.0, actual=None,
         verdict="warn", created=None, archived=False):
    version = ensure_version(db, NextDayPredictor())
    direction, confidence = service.direction_confidence(last, forecast, low, high, 1.96)
    run = PredictionRun(
        source="live", ticker=ticker, market="SPY", label=ticker, last_date=day - timedelta(days=1),
        next_date=day, last_close=last, model="Ridge regression", forecast_price=forecast,
        forecast_low=low, forecast_high=high, direction=direction, confidence=confidence, verdict=verdict,
        holdout_confirmed=False, result={}, model_version_id=version.id, actual_close=actual,
        created_at=created or datetime(2026, 11, 1, 12), archived_at=datetime(2026, 11, 5) if archived else None)
    db.add(run)
    db.commit()
    return run


def test_wilson_interval():
    low, high = lab.wilson(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-4) and high == pytest.approx(0.7634, abs=1e-4)
    assert lab.wilson(0, 0) is None
    assert lab.wilson(10, 10)[1] == pytest.approx(1.0)


def test_direction_confidence():
    assert service.direction_confidence(100, 101, 98, 104, 1.96) == ("up", pytest.approx(0.7432, abs=1e-4))
    d, c = service.direction_confidence(100, 99.9, 90, 110, 1.96)
    assert d == "down" and 0.5 < c < 0.51                    # a tiny call inside a wide range: a coin flip
    assert service.direction_confidence(100, 100, 98, 102, 1.96) == ("flat", 0.5)


def test_report_scores_dedupes_and_counts():
    today = DAY + timedelta(days=10)
    with SessionLocal() as db:
        _add(db, actual=102.0)                                          # up called, up happened, in range
        _add(db, actual=95.0, created=datetime(2026, 11, 1, 13))        # repeat of the same day: skipped
        _add(db, ticker="BBB", forecast=99.0, actual=105.0, archived=True)   # wrong way, outside the range; archived still counts
        _add(db, ticker="CCC", day=DAY + timedelta(days=3))             # due, no close yet
        _add(db, ticker="DDD", day=today)                               # forecast day not here yet
        r = lab.report(db.query(PredictionRun).all(), today=today)

    assert r["counts"] == {"runs": 5, "repeatsSkipped": 1, "scored": 2, "awaitingClose": 1,
                           "upcoming": 1, "uploads": 0}
    s = r["summary"]
    assert s["direction"]["rate"] == 0.5 and s["alwaysUp"] == 1.0
    mae = (abs(101 / 102 - 1) + abs(99 / 105 - 1)) / 2
    naive = (abs(100 / 102 - 1) + abs(100 / 105 - 1)) / 2
    assert s["meanAbsError"] == pytest.approx(mae) and s["skill"] == pytest.approx(1 - mae / naive)
    assert s["inRange"]["rate"] == 0.5
    assert r["assessment"] == {"enough": False, "needed": lab.MIN_TO_JUDGE - 2}
    assert [g["label"] for g in r["byTicker"]] == ["AAA", "BBB"]
    assert r["byMonth"][0]["key"] == "2026-11"
    assert sum(b["scored"] for b in r["calibration"]) == 2
    t = r["timeline"]                                               # running record, in forecast-day order
    assert [p["n"] for p in t] == [1, 2] and [p["rate"] for p in t] == [1.0, 0.5]
    assert t[1]["low"] < 0.5 < t[1]["high"]


def test_assessment_with_enough_forecasts():
    with SessionLocal() as db:
        for i in range(30):                 # right on direction 27 times out of 30, always closer than no change
            hit = i >= 3
            _add(db, ticker=f"T{i}", forecast=101.0, actual=101.5 if hit else 99.5)
        r = lab.report(db.query(PredictionRun).all())
    a = r["assessment"]
    assert a["enough"] and a["direction"] == "better"
    assert r["summary"]["direction"]["low"] > 0.5


def test_lab_endpoint(client):
    assert client.get(f"{BASE}/lab").status_code == 401
    h = admin_headers(client)
    res = client.get(f"{BASE}/live/AAA", headers=h)
    assert res.status_code == 200, res.text
    run = client.get(f"{BASE}/runs", headers=h).json()["items"][0]
    assert run["direction"] in ("up", "down", "flat") and 0.5 <= run["confidence"] <= 1
    body = client.get(f"{BASE}/lab", headers=h).json()
    assert body["counts"]["runs"] == 1 and body["counts"]["scored"] == 0 and body["tickers"] == ["AAA"]
    assert client.get(f"{BASE}/lab", params={"ticker": "ZZZ"}, headers=h).json()["counts"]["runs"] == 0

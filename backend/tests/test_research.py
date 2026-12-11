"""DuckDB analytics and the Parquet research export."""
import io
import zipfile
from datetime import date, timedelta

import duckdb
import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.db import SessionLocal  # noqa: E402
from app.marketdata import FakeProvider, MarketDataService, set_provider  # noqa: E402
from app.research.stats import market_stats  # noqa: E402
from app.marketdata.service import refresh_period as _refresh_period  # noqa: E402

BASE = "/api/admin/market"


@pytest.fixture(autouse=True)
def fake_market():
    provider = FakeProvider()
    set_provider(provider)
    yield provider
    set_provider(None)


def _save(frames: dict[str, pd.DataFrame]):
    with SessionLocal() as db:
        md = MarketDataService(db, FakeProvider(frames))
        for t in frames:
            md.history(t, "1y")


def test_stats_match_pandas():
    walk = FakeProvider()._walk("AAA", 300)["Close"]
    other = FakeProvider()._walk("BBB", 300)["Close"]
    twin = walk * 3                                      # same daily returns as AAA
    _save({"AAA": walk.to_frame("Close"), "BBB": other.to_frame("Close"), "TWIN": twin.to_frame("Close")})
    with SessionLocal() as db:
        result = market_stats(db, ["AAA", "BBB", "TWIN", "NONE"])

    stats = {s["ticker"]: s for s in result["stats"]}
    assert list(stats) == ["AAA", "BBB", "TWIN"]           # no saved prices: left out
    a, last = stats["AAA"], walk.index[-1]
    base_1m = walk[walk.index <= last - pd.DateOffset(months=1)].iloc[-1]
    assert a["returns"]["1m"] == pytest.approx(walk.iloc[-1] / base_1m - 1)
    base_ytd = walk[walk.index < pd.Timestamp(last.year, 1, 1)]
    if len(base_ytd):
        assert a["returns"]["ytd"] == pytest.approx(walk.iloc[-1] / base_ytd.iloc[-1] - 1)
    window = walk.index > last - pd.DateOffset(months=3)
    assert a["volatility3m"] == pytest.approx(np.log(walk / walk.shift())[window].std() * np.sqrt(252))
    year = walk[walk.index > last - pd.DateOffset(years=1)]
    assert a["maxDrawdown1y"] == pytest.approx((year / year.cummax() - 1).min())
    assert a["fromHigh"] == pytest.approx(walk.iloc[-1] / year.max() - 1)
    in_lookback = walk.index >= pd.Timestamp(date.today() - timedelta(days=400))   # stats.LOOKBACK_DAYS
    assert a["returns"]["1y"] is not None and a["savedDays"] == int(in_lookback.sum())

    c = result["correlation"]
    assert c["tickers"] == ["AAA", "BBB", "TWIN"]
    m = dict(zip(c["tickers"], c["matrix"]))
    assert m["AAA"][2] == pytest.approx(1.0) and m["TWIN"][0] == pytest.approx(1.0)
    assert abs(m["AAA"][1]) < 0.3                          # independent random walks


def test_returns_need_enough_history_and_ignore_gaps():
    end = pd.Timestamp(date.today())
    days = pd.bdate_range(end=end, periods=40)
    short = pd.DataFrame({"Close": np.linspace(100, 120, 40)}, index=days)
    gappy = short.drop(short.index[10:30])               # a 4-week hole in saved prices
    _save({"SHORT": short, "GAPPY": gappy})
    with SessionLocal() as db:
        stats = {s["ticker"]: s for s in market_stats(db, ["SHORT", "GAPPY"])["stats"]}
    assert stats["SHORT"]["returns"]["1m"] is not None
    assert stats["SHORT"]["returns"]["3m"] is None and stats["SHORT"]["returns"]["1y"] is None
    assert stats["SHORT"]["volatility3m"] is None or stats["SHORT"]["volatility3m"] >= 0
    # 1-month return still uses the last close on/before a month ago, even across the hole
    base = gappy[gappy.index <= gappy.index[-1] - pd.DateOffset(months=1)]["Close"].iloc[-1]
    assert stats["GAPPY"]["returns"]["1m"] == pytest.approx(120 / base - 1)


def test_refresh_period_reaches_back_past_last_saved_day():
    today = date.today()
    assert _refresh_period(None) == "2y"
    assert _refresh_period({"days": 50, "last": today}) == "2y"
    assert _refresh_period({"days": 300, "last": today - timedelta(days=3)}) == "1mo"
    assert _refresh_period({"days": 300, "last": today - timedelta(days=60)}) == "3mo"
    assert _refresh_period({"days": 300, "last": today - timedelta(days=120)}) == "6mo"
    assert _refresh_period({"days": 300, "last": today - timedelta(days=300)}) == "1y"
    assert _refresh_period({"days": 300, "last": today - timedelta(days=400)}) == "2y"


def test_analytics_endpoint(client):
    assert client.get(BASE + "/analytics").status_code == 401
    h = admin_headers(client)
    assert client.get(BASE + "/analytics", headers=h).json()["stats"] == []
    client.post(BASE + "/watchlist", json={"ticker": "MSFT"}, headers=h)
    client.post(BASE + "/watchlist", json={"ticker": "SPY"}, headers=h)    # also a benchmark
    client.post(BASE + "/refresh", headers=h)
    body = client.get(BASE + "/analytics", headers=h).json()
    assert [(s["ticker"], s["benchmark"]) for s in body["stats"]] == [
        ("MSFT", False), ("SPY", False), ("QQQ", True), ("IWM", True)]
    assert body["correlation"]["tickers"] == ["MSFT", "SPY", "QQQ", "IWM"]
    assert all(len(row) == 4 for row in body["correlation"]["matrix"])


def test_export_zip(client, tmp_path):
    assert client.get(BASE + "/export.zip").status_code == 401
    h = admin_headers(client)
    client.post(BASE + "/watchlist", json={"ticker": "MSFT", "note": "it's \"quoted\""}, headers=h)
    run_id = client.get("/api/admin/predictor/live/MSFT", params={"market": "none", "period": "5y"},
                        headers=h).json()["runId"]
    client.get(BASE + "/scores", headers=h)               # saves the day's score snapshots
    r = client.get(BASE + "/export.zip", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert f'syntro-research-{date.today().isoformat()}.zip' in r.headers["content-disposition"]

    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = sorted(n.split("/", 1)[1] for n in zf.namelist())
    assert names == ["README.txt", "model_versions.parquet", "prediction_runs.parquet", "price_bars.parquet",
                     "score_snapshots.parquet", "watchlist.parquet"]
    zf.extractall(tmp_path)
    folder = next(tmp_path.iterdir())
    con = duckdb.connect()
    bars = folder / "price_bars.parquet"
    assert con.execute(f"SELECT count(*) FROM '{bars}' WHERE ticker = 'MSFT'").fetchone()[0] == 1260
    assert con.execute(f"SELECT typeof(day) FROM '{bars}' LIMIT 1").fetchone()[0] == "DATE"
    run = con.execute(f"SELECT id, model_version, result_json FROM '{folder / 'prediction_runs.parquet'}'").fetchone()
    assert run[0] == run_id and run[1] == "next-day 1.0.0" and '"forecast"' in run[2]
    snap = con.execute(f"SELECT typeof(day), trend_score IS NOT NULL, weights_json "
                       f"FROM '{folder / 'score_snapshots.parquet'}' WHERE ticker = 'MSFT'").fetchone()
    assert snap[0] == "DATE" and snap[1] and '"trend": 20' in snap[2]
    assert con.execute(f"SELECT confidence FROM '{folder / 'prediction_runs.parquet'}'").fetchone()[0] > 0.5
    note = con.execute(f"SELECT note FROM '{folder / 'watchlist.parquet'}'").fetchone()[0]
    assert note == 'it\'s "quoted"'
    con.close()

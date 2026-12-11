"""
Admin market dashboard API: the watchlist of stocks being watched and assessed, saved price
history, live quotes, and the latest forecast for each stock. Admin sign-in required.

  GET    /api/admin/market/watchlist             watchlist + benchmarks from saved data (no network)
  POST   /api/admin/market/watchlist             add a ticker (checks it has prices, saves two years)
  PATCH  /api/admin/market/watchlist/{id}        edit the note
  DELETE /api/admin/market/watchlist/{id}        stop watching (saved prices and forecasts stay)
  POST   /api/admin/market/refresh               fetch recent prices for every watched ticker
  GET    /api/admin/market/quotes?tickers=A,B    live quotes (cached 30 s by the provider)
  GET    /api/admin/market/history/{ticker}      daily bars for a chart (saved as they're fetched)
  GET    /api/admin/market/indicators/{ticker}   daily bars with technical indicators, and a reading of each
  GET    /api/admin/market/analytics             returns, volatility, drawdowns, correlations (DuckDB)
  GET    /api/admin/market/export.zip            research data as Parquet files (DuckDB)
  GET    /api/admin/market/scores                opportunity scores (saves the day's first snapshot)
  PUT    /api/admin/market/scores/weights        change the factor weights
  GET    /api/admin/market/report/{ticker}       full QuantStats report vs the first benchmark (HTML)
  GET    /api/admin/market/overview              indexes, sectors and large US/Canadian stocks (saved prices)
  POST   /api/admin/market/overview/refresh      fetch recent prices for the overview, then return it
  GET    /api/admin/market/stock/{ticker}        everything about one stock: stats, risk, score, forecasts
  GET    /api/admin/market/stock/{ticker}/profile  what the company or fund is (from the provider)
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..marketdata import MarketDataError, get_provider, market_data, validate_ticker
from ..models import Portfolio, PortfolioTransaction, PredictionRun, ScoreSnapshot, WatchlistItem, now
from ..predictor import service
from ..research.export import export_zip
from ..research import indicators, overview as market_overview, scoring
from ..research.universe import BY_TICKER, SECTOR_BY_KEY, STOCKS, region_of
from ..research.quant import CSP as REPORT_CSP, ReportError, risk_metrics, tearsheet_html
from ..research.stats import market_stats
from ..security import require_admin

router = APIRouter(prefix="/api/admin/market", tags=["admin: market"], dependencies=[Depends(require_admin)])

SPARK_DAYS = 63            # about three months of trading days
MAX_QUOTES = 30
WORKERS = 4                # parallel provider calls; stay polite to Yahoo
CHART_PERIODS = ("3mo", "6mo", "1y", "2y", "5y")


# ---------- schemas ----------
class WatchlistIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=15)
    note: str = Field(default="", max_length=300)


class WatchlistPatch(BaseModel):
    note: str = Field(max_length=300)


class WeightsIn(BaseModel):
    weights: dict[str, int]


# ---------- helpers ----------
def _spark(md, ticker: str) -> list[dict]:
    start = date.today() - timedelta(days=SPARK_DAYS * 7 // 5 + 10)
    frame = md.stored(ticker, start).tail(SPARK_DAYS)
    return [{"date": d.strftime("%Y-%m-%d"), "close": float(c)} for d, c in frame["Close"].items()]


def _latest_runs(db: Session, tickers: list[str]) -> dict[str, PredictionRun]:
    """Newest live run per ticker, archived ones included (the record is permanent)."""
    if not tickers:
        return {}
    latest: dict[str, PredictionRun] = {}
    rows = db.scalars(select(PredictionRun).where(PredictionRun.ticker.in_(tickers))
                      .order_by(PredictionRun.created_at.desc(), PredictionRun.id.desc()))
    for run in rows:
        latest.setdefault(run.ticker, run)
    return latest


def _records(db: Session, tickers: list[str]) -> dict[str, dict]:
    if not tickers:
        return {}
    by_ticker: dict[str, list[dict]] = {t: [] for t in tickers}
    for r in db.scalars(select(PredictionRun).where(PredictionRun.ticker.in_(tickers),
                                                    PredictionRun.actual_close.is_not(None))):
        by_ticker[r.ticker].append({"score": service.score(r.last_close, r.forecast_price, r.forecast_low,
                                                           r.forecast_high, r.actual_close)})
    return {t: service.summarize_scores(runs) for t, runs in by_ticker.items()}


def _run_brief(run: PredictionRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id, "created_at": run.created_at, "last_date": run.last_date, "next_date": run.next_date,
        "last_close": run.last_close, "model": run.model, "forecast_price": run.forecast_price,
        "forecast_low": run.forecast_low, "forecast_high": run.forecast_high, "verdict": run.verdict,
        "actual_close": run.actual_close, "archived": run.archived_at is not None,
        "model_version": {"id": run.model_version.id, "name": run.model_version.name,
                          "version": run.model_version.version},
        "score": service.score(run.last_close, run.forecast_price, run.forecast_low, run.forecast_high,
                               run.actual_close),
    }


def _item(item: WatchlistItem, md, coverage: dict, latest: dict, records: dict) -> dict:
    cov = coverage.get(item.ticker)
    return {
        "id": item.id, "ticker": item.ticker, "note": item.note, "added_at": item.added_at,
        "saved": {"days": cov["days"], "first": cov["first"], "last": cov["last"]} if cov else None,
        "spark": _spark(md, item.ticker),
        "latestRun": _run_brief(latest.get(item.ticker)),
        "trackRecord": records.get(item.ticker, {"scored": 0}),
    }


def _get_item(db: Session, item_id: int) -> WatchlistItem:
    item = db.get(WatchlistItem, item_id)
    if not item:
        raise HTTPException(404, "Not on the watchlist")
    return item


def _benchmarks() -> list[str]:
    out = []
    for t in settings.market_benchmarks:
        try:
            out.append(validate_ticker(t))
        except MarketDataError:
            continue
    return out


# ---------- watchlist ----------
@router.get("/watchlist")
def watchlist(db: Session = Depends(get_db)):
    md = market_data(db)
    items = db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at, WatchlistItem.id)).all()
    tickers = [i.ticker for i in items]
    coverage = md.coverage(tickers + _benchmarks())
    latest, records = _latest_runs(db, tickers), _records(db, tickers)
    return {
        "provider": {"name": md.provider.name, "label": md.provider.label},
        "benchmarks": [{"ticker": t, "spark": _spark(md, t), "saved": coverage.get(t)} for t in _benchmarks()],
        "items": [_item(i, md, coverage, latest, records) for i in items],
    }


@router.post("/watchlist", status_code=status.HTTP_201_CREATED)
def add_to_watchlist(body: WatchlistIn, db: Session = Depends(get_db)):
    try:
        ticker = validate_ticker(body.ticker)
    except MarketDataError as exc:
        raise HTTPException(422, str(exc)) from exc
    if db.scalar(select(WatchlistItem).where(WatchlistItem.ticker == ticker)):
        raise HTTPException(409, f"{ticker} is already on the watchlist.")
    md = market_data(db)
    try:
        md.history(ticker, "2y")       # checks the symbol has prices, and saves two years (a full 1-year return)
    except MarketDataError as exc:
        raise HTTPException(404 if "No price data" in str(exc) else 502, str(exc)) from exc
    item = WatchlistItem(ticker=ticker, note=body.note.strip())
    db.add(item)
    db.commit()
    return _item(item, md, md.coverage([ticker]), _latest_runs(db, [ticker]), _records(db, [ticker]))


@router.patch("/watchlist/{item_id}")
def edit_watchlist_item(item_id: int, body: WatchlistPatch, db: Session = Depends(get_db)):
    item = _get_item(db, item_id)
    item.note = body.note.strip()
    db.commit()
    md = market_data(db)
    return _item(item, md, md.coverage([item.ticker]), _latest_runs(db, [item.ticker]),
                 _records(db, [item.ticker]))


@router.delete("/watchlist/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_from_watchlist(item_id: int, db: Session = Depends(get_db)):
    db.delete(_get_item(db, item_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- live data ----------
@router.post("/refresh")
def refresh(db: Session = Depends(get_db)):
    """Fetch recent bars for every watched ticker and benchmark, in parallel, and save them."""
    tickers = [i.ticker for i in db.scalars(select(WatchlistItem))] + _benchmarks()
    result = market_data(db).refresh(tickers, WORKERS)
    return {**result, "at": now().isoformat(timespec="seconds")}


@router.get("/quotes")
def quotes(tickers: str = Query(..., max_length=600)):
    wanted = list(dict.fromkeys(t.strip().upper() for t in tickers.split(",") if t.strip()))[:MAX_QUOTES]
    provider = get_provider()

    def fetch(ticker: str):
        try:
            return provider.quote(ticker), None
        except MarketDataError as exc:
            return None, {"ticker": ticker, "error": str(exc)}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(fetch, wanted))
    return {"quotes": [q for q, _ in results if q], "failed": [e for _, e in results if e]}


@router.get("/analytics")
def analytics(db: Session = Depends(get_db)):
    """Stats and risk numbers for the watchlist, then the benchmarks, from saved prices only."""
    watched = [i.ticker for i in db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at, WatchlistItem.id))]
    benchmarks = [t for t in _benchmarks() if t not in watched]
    beta_vs = _benchmarks()[0] if _benchmarks() else None
    result = market_stats(db, watched + benchmarks)
    risk = risk_metrics(db, [s["ticker"] for s in result["stats"]], beta_vs)
    for s in result["stats"]:
        s["benchmark"] = s["ticker"] in benchmarks
        s["risk"] = risk.get(s["ticker"])
    result["betaBenchmark"] = beta_vs
    return result


def _scores(db: Session) -> dict:
    watched = [i.ticker for i in db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at, WatchlistItem.id))]
    benchmarks = [t for t in _benchmarks() if t not in watched]
    result = scoring.compute(db, watched + benchmarks)
    for row in result["scores"]:
        row["benchmark"] = row["ticker"] in benchmarks
    result["snapshotsAdded"] = scoring.snapshot(db, result)
    return result


@router.get("/scores")
def scores(db: Session = Depends(get_db)):
    """Opportunity scores for the watchlist, then the benchmarks, from saved data only."""
    return _scores(db)


@router.put("/scores/weights")
def set_score_weights(body: WeightsIn, db: Session = Depends(get_db)):
    unknown = set(body.weights) - set(scoring.FACTOR_KEYS)
    if unknown:
        raise HTTPException(422, f"Unknown factor: {', '.join(sorted(unknown))}")
    if any(not 0 <= w <= 100 for w in body.weights.values()):
        raise HTTPException(422, "Weights must be between 0 and 100.")
    merged = {**scoring.get_weights(db), **body.weights}
    if not any(w for k, w in merged.items() if k != "forecast"):
        raise HTTPException(422, "At least one factor other than the forecast needs a weight above 0.")
    scoring.set_weights(db, merged)
    return _scores(db)


@router.get("/export.zip")
def export(db: Session = Depends(get_db)):
    data, filename = export_zip(db)
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/report/{ticker}", response_class=HTMLResponse)
def report(ticker: str, db: Session = Depends(get_db)):
    """A full QuantStats tearsheet: five years of prices (fetched and saved) against SPY."""
    benchmarks = _benchmarks()
    try:
        html, info = tearsheet_html(db, ticker, benchmarks[0] if benchmarks else None)
    except ReportError as exc:
        raise HTTPException(400, str(exc)) from exc
    except MarketDataError as exc:
        raise HTTPException(404 if "No price data" in str(exc) else 502, str(exc)) from exc
    headers = {
        "Content-Security-Policy": REPORT_CSP,      # self-contained: inline styles and SVG charts
        "X-Report-Source": info["source"] + (" (stale)" if info["stale"] else ""),
        "Content-Disposition": f'inline; filename="{info["ticker"]}-report.html"',
    }
    return HTMLResponse(html, headers=headers)


INDICATOR_PERIODS = {"3mo": 63, "6mo": 126, "1y": 252, "2y": 504}


@router.get("/indicators/{ticker}")
def ticker_indicators(ticker: str, period: str = Query("1y"), db: Session = Depends(get_db)):
    """Bars for the period plus indicators, computed over a year more so the 200-day average is ready."""
    if period not in INDICATOR_PERIODS:
        raise HTTPException(400, f"period must be one of {', '.join(INDICATOR_PERIODS)}")
    fetch = "3y" if period == "2y" else "2y"
    try:
        h = market_data(db).history(ticker, fetch)
    except MarketDataError as exc:
        raise HTTPException(404 if "No price data" in str(exc) else 502, str(exc)) from exc
    frame = h.frame.dropna(subset=["Close"])
    ind = indicators.compute(frame)
    return {"ticker": validate_ticker(ticker), "period": period, "source": h.source, "stale": h.stale,
            "points": indicators.series(frame, ind, INDICATOR_PERIODS[period]),
            "readings": indicators.readings(frame, ind) if len(frame) else []}


@router.get("/history/{ticker}")
def history(ticker: str, period: str = Query("1y"), db: Session = Depends(get_db)):
    if period not in CHART_PERIODS:
        raise HTTPException(400, f"period must be one of {', '.join(CHART_PERIODS)}")
    try:
        h = market_data(db).history(ticker, period)
    except MarketDataError as exc:
        raise HTTPException(404 if "No price data" in str(exc) else 502, str(exc)) from exc
    points = []
    for d, row in h.frame.iterrows():
        point = {"date": pd.Timestamp(d).strftime("%Y-%m-%d"), "close": float(row["Close"])}
        for col, key in (("Open", "open"), ("High", "high"), ("Low", "low"), ("Volume", "volume")):
            if col in row and not pd.isna(row[col]):
                point[key] = float(row[col])
        points.append(point)
    return {"ticker": validate_ticker(ticker), "period": period, "source": h.source, "stale": h.stale,
            "points": points}


# ---------- overview ----------
def _watched(db: Session) -> list[str]:
    return [i.ticker for i in db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at, WatchlistItem.id))]


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    """From saved prices only; `due` says when a refresh is worth asking for."""
    return market_overview.build(db, _watched(db))


@router.post("/overview/refresh")
def refresh_overview(db: Session = Depends(get_db)):
    watched = _watched(db)
    result = market_overview.refresh(market_data(db), watched)
    return {**market_overview.build(db, watched), "failed": result["failed"], "newDays": result["newDays"]}


# ---------- one stock ----------
STOCK_MIN_DAYS = 260          # enough for the 200-day average and a year of returns
STOCK_MAX_AGE = 3             # days since the last saved close before fetching again
SCORE_HISTORY = 250


def _ticker_or_400(ticker: str) -> str:
    try:
        return validate_ticker(ticker)
    except MarketDataError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/stock/{ticker}")
def stock(ticker: str, db: Session = Depends(get_db)):
    """
    One stock in full, from saved prices: fetches two years first when too few are saved or
    they're out of date (and carries on with saved prices if the provider fails).
    """
    t = _ticker_or_400(ticker)
    md = market_data(db)
    cov = md.coverage([t]).get(t)
    fetch_error = None
    if not cov or cov["days"] < STOCK_MIN_DAYS or (date.today() - cov["last"]).days > STOCK_MAX_AGE:
        try:
            md.history(t, "2y", fallback=False)
        except MarketDataError as exc:
            if not cov:
                raise HTTPException(404 if "No price data" in str(exc) or "valid ticker" in str(exc) else 502,
                                    str(exc)) from exc
            fetch_error = str(exc)
    cov = md.coverage([t]).get(t)

    benchmarks = _benchmarks()
    beta_vs = next((b for b in benchmarks if b != t), None)
    stats = market_stats(db, [t], correlation=False)["stats"]
    risk = risk_metrics(db, [t], beta_vs).get(t)
    scores = scoring.compute(db, [t])
    snapshots = db.scalars(select(ScoreSnapshot).where(ScoreSnapshot.ticker == t)
                           .order_by(ScoreSnapshot.day.desc()).limit(SCORE_HISTORY)).all()
    item = db.scalar(select(WatchlistItem).where(WatchlistItem.ticker == t))
    held = db.execute(select(Portfolio.id, Portfolio.name, Portfolio.kind).join(PortfolioTransaction)
                      .where(PortfolioTransaction.ticker == t).distinct().order_by(Portfolio.name)).all()

    member = BY_TICKER.get(t)
    region = member.region if member else region_of(t)
    sector = SECTOR_BY_KEY.get(member.sector) if member and member.sector else None
    peer_list = [m for m in STOCKS if sector and m.sector == sector.key and m.ticker != t]
    peer_funds = [f for f in ((sector.us, sector.ca) if sector else ()) if f and f != t]
    peer_stats = {s["ticker"]: s for s in market_stats(db, [m.ticker for m in peer_list] + peer_funds,
                                                       correlation=False)["stats"]}
    peers = [{"ticker": f, "name": f"{sector.label} sector ({'Canada' if f.endswith('.TO') else 'US'})", "fund": True}
             for f in peer_funds] + [{"ticker": m.ticker, "name": m.name, "fund": False} for m in peer_list]
    for p in peers:
        s = peer_stats.get(p["ticker"])
        p["returns"] = s["returns"] if s else None

    return {
        "ticker": t, "name": member.name if member else None, "kind": member.kind if member else None,
        "region": region, "currency": "CAD" if region == "CA" else "USD",
        "sector": {"key": sector.key, "label": sector.label} if sector else None,
        "saved": {"days": cov["days"], "first": cov["first"], "last": cov["last"]} if cov else None,
        "fetchError": fetch_error,
        "watch": {"id": item.id, "note": item.note, "added_at": item.added_at} if item else None,
        "stats": stats[0] if stats else None,
        "risk": risk, "betaBenchmark": beta_vs,
        "score": {k: v for k, v in scores.items() if k != "scores"} | {"row": scores["scores"][0]},
        "scoreHistory": [{"day": s.day, "score": s.score, "close": s.close} for s in reversed(snapshots)],
        "latestRun": _run_brief(_latest_runs(db, [t]).get(t)),
        "trackRecord": _records(db, [t])[t],
        "portfolios": [{"id": i, "name": n, "kind": k} for i, n, k in held],
        "peers": peers,
    }


@router.get("/stock/{ticker}/profile")
def stock_profile(ticker: str):
    t = _ticker_or_400(ticker)
    try:
        return get_provider().profile(t)
    except MarketDataError as exc:
        raise HTTPException(404, str(exc)) from exc

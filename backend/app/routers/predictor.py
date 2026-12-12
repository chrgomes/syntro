"""
Admin Predictor API: next-day stock forecasts with honest evaluation, a permanent run
history tagged by model version, and scoring of past forecasts against real closes.
Research tool only, admin sign-in required.

  GET    /api/admin/predictor/status            data provider, model, optional sources
  GET    /api/admin/predictor/demo              synthetic demo (not saved)
  GET    /api/admin/predictor/live/{ticker}     live run from the market data provider (saved)
  POST   /api/admin/predictor/upload            run on uploaded CSVs (saved)
  GET    /api/admin/predictor/quote/{ticker}    latest quote (cached 30 s)
  GET    /api/admin/predictor/model-versions    every model version with its track record
  GET    /api/admin/predictor/runs              run history + track record
  GET    /api/admin/predictor/runs/{id}         one run with its full dashboard payload
  PATCH  /api/admin/predictor/runs/{id}         review status, notes, archive / restore
  POST   /api/admin/predictor/runs/check        fill in real closes for due live runs
  POST   /api/admin/predictor/batch             forecast every watched stock, in the background
  GET    /api/admin/predictor/batch             progress of the current or last batch
  GET    /api/admin/predictor/lab               Performance Lab: accuracy, calibration, breakdowns
  POST   /api/admin/predictor/backtest          start a backtest: the forecasts as a trading rule (not saved)
  GET    /api/admin/predictor/backtest          its progress and result

Runs are permanent: there is no delete. Archiving hides a run from the default list but
never from the track record, so results can't be improved by hiding misses.
"""
from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..marketdata import MarketDataError, get_provider, market_data, validate_ticker
from ..models import AdminUser, ModelVersion, PredictionRun, WatchlistItem, now
from ..predictor import backtest as bt, backtest_job, batch, service
from ..predictor.adapter import ModelVersionMismatch, ensure_version, get_predictor
from ..predictor.engine import read_csv_bytes, run_demo
from ..predictor.lab import report as lab_report
from ..predictor.store import save_run
from ..predictor.market_data import alpha_vantage_key, load_live_data
from ..security import require_admin

router = APIRouter(prefix="/api/admin/predictor", tags=["admin: predictor"])
auth = [Depends(require_admin)]

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# 2y is too short: the 12-month momentum feature uses ~252 days, leaving fewer than MIN_ROWS.
ALLOWED_PERIODS = {"3y", "5y", "10y"}


# ---------- schemas ----------
class ModelVersionRef(BaseModel):
    id: int
    name: str
    version: str


class RunSummary(BaseModel):
    id: int
    created_at: datetime
    source: str
    ticker: str | None
    market: str | None
    label: str
    last_date: date
    next_date: date
    last_close: float
    model: str
    model_version: ModelVersionRef
    forecast_price: float
    forecast_low: float
    forecast_high: float
    direction: str
    confidence: float
    verdict: str
    holdout_confirmed: bool
    review_status: str
    notes: str
    actual_close: float | None
    archived_at: datetime | None
    score: dict | None = None


class RunList(BaseModel):
    items: list[RunSummary]
    total: int
    page: int
    page_size: int
    trackRecord: dict


class RunUpdate(BaseModel):
    review_status: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=4000)
    archived: bool | None = None


class ModelVersionOut(ModelVersionRef):
    description: str
    settings: dict
    created_at: datetime
    current: bool
    runs: int
    trackRecord: dict


def _summary(run: PredictionRun) -> RunSummary:
    out = RunSummary.model_validate(run, from_attributes=True)
    out.score = service.score(run.last_close, run.forecast_price, run.forecast_low, run.forecast_high,
                              run.actual_close)
    return out


def _record(runs: list[PredictionRun]) -> dict:
    return service.summarize_scores([{"score": _summary(r).score} for r in runs if r.actual_close is not None])


def _predict(stock, market, source: str) -> dict:
    return get_predictor().predict(stock, market, source)


def _save(db: Session, user: AdminUser, result: dict, label: str) -> dict:
    try:
        _, payload = save_run(db, user.id, result, label)
    except ModelVersionMismatch as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return payload


# ---------- predictions ----------
@lru_cache(maxsize=1)
def _demo() -> dict:
    p = get_predictor()
    return {**run_demo(), "sources": ["Synthetic demo data with a planted signal"],
            "modelVersion": {"id": None, "name": p.name, "version": p.version}}


@router.get("/status", dependencies=auth)
def predictor_status():
    provider, predictor = get_provider(), get_predictor()
    return {
        "marketData": {"name": provider.name, "label": provider.label},
        "model": {"name": predictor.name, "version": predictor.version},
        "yahooFinance": provider.name == "yahoo",
        "alphaVantageSentiment": alpha_vantage_key() is not None,
    }


@router.get("/demo", dependencies=auth)
def demo():
    return _demo()


@router.get("/live/{ticker}")
def live(
    ticker: str,
    market: str = Query("SPY", max_length=15, description='Market index ticker, or "none"'),
    period: str = Query("5y"),
    user: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if period not in ALLOWED_PERIODS:
        raise HTTPException(400, f"period must be one of {', '.join(sorted(ALLOWED_PERIODS))}")
    market_ticker = None if market.strip().lower() in ("", "none") else market
    try:
        stock_df, market_df, sources = load_live_data(market_data(db), ticker, market_ticker, period)
        result = _predict(stock_df, market_df, "live")
    except MarketDataError as exc:
        raise HTTPException(404 if "No price data" in str(exc) else 400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    result = {**result, "ticker": ticker.strip().upper(),
              "market": market_ticker.upper() if market_ticker else None, "sources": sources}
    return _save(db, user, result, result["ticker"])


async def _read(file: UploadFile, label: str) -> bytes:
    raw = await file.read()
    if not raw:
        raise HTTPException(400, f"{label} file is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"{label} file is larger than 10 MB.")
    return raw


@router.post("/upload", max_body_size=2 * MAX_UPLOAD_BYTES + 64 * 1024)     # two files and the form around them
async def upload(
    stock: UploadFile = File(...),
    market: UploadFile | None = File(None),
    user: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from fastapi.concurrency import run_in_threadpool

    try:
        stock_df = read_csv_bytes(await _read(stock, "Stock"), stock.filename or "stock.csv")
        market_df = None
        sources = [f"Uploaded file {stock.filename}"]
        if market is not None and market.filename:
            market_df = read_csv_bytes(await _read(market, "Market"), market.filename)
            sources.append(f"Uploaded market file {market.filename}")
        result = await run_in_threadpool(_predict, stock_df, market_df, "upload")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _save(db, user, {**result, "sources": sources}, stock.filename or "Uploaded CSV")


@router.get("/quote/{ticker}", dependencies=auth)
def quote(ticker: str):
    try:
        return get_provider().quote(ticker)
    except MarketDataError as exc:
        raise HTTPException(404, str(exc)) from exc


# ---------- model versions ----------
@router.get("/model-versions", response_model=list[ModelVersionOut], dependencies=auth)
def model_versions(db: Session = Depends(get_db)):
    current = get_predictor()
    counts = dict(db.execute(select(PredictionRun.model_version_id, func.count())
                             .group_by(PredictionRun.model_version_id)).all())
    out = []
    for v in db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc())):
        scored = db.scalars(select(PredictionRun).where(PredictionRun.model_version_id == v.id,
                                                        PredictionRun.actual_close.is_not(None))).all()
        out.append(ModelVersionOut(
            id=v.id, name=v.name, version=v.version, description=v.description, settings=v.settings,
            created_at=v.created_at, current=(v.name, v.version) == (current.name, current.version),
            runs=counts.get(v.id, 0), trackRecord=_record(scored),
        ))
    return out


# ---------- history ----------
@router.post("/batch", status_code=202)
def start_batch(user: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
    """Forecast every stock on the watchlist. Returns the running batch if one is under way."""
    tickers = [i.ticker for i in db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at, WatchlistItem.id))]
    if not tickers:
        raise HTTPException(400, "The watchlist is empty. Add stocks on the Market page first.")
    # Record the model version here, committed, before the background thread starts: the thread then only
    # reads it, so nothing it writes is pending while this request's session closes.
    try:
        ensure_version(db, get_predictor())
        db.commit()
    except ModelVersionMismatch as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    snapshot, started = batch.start(tickers, user.id)
    return {**snapshot, "started": started}


@router.get("/batch", dependencies=auth)
def batch_status():
    return {"batch": batch.current()}


@router.get("/lab", dependencies=auth)
def lab(
    ticker: str | None = Query(default=None, max_length=15),
    model_version_id: int | None = Query(default=None, ge=1),
    since: date | None = Query(default=None, description="forecast day on or after"),
    until: date | None = Query(default=None, description="forecast day on or before"),
    db: Session = Depends(get_db),
):
    """How saved forecasts did, archived runs included. Tickers on file are listed for the filter."""
    stmt = select(PredictionRun)
    if ticker:
        stmt = stmt.where(PredictionRun.ticker == ticker.strip().upper())
    if model_version_id:
        stmt = stmt.where(PredictionRun.model_version_id == model_version_id)
    if since:
        stmt = stmt.where(PredictionRun.next_date >= since)
    if until:
        stmt = stmt.where(PredictionRun.next_date <= until)
    tickers = db.scalars(select(PredictionRun.ticker).where(PredictionRun.ticker.is_not(None))
                         .distinct().order_by(PredictionRun.ticker)).all()
    return {**lab_report(db.scalars(stmt).all()), "tickers": tickers}


@router.get("/runs", response_model=RunList, dependencies=auth)
def list_runs(
    ticker: str | None = Query(default=None, max_length=15),
    review_status: str | None = Query(default=None, max_length=20),
    model_version_id: int | None = Query(default=None, ge=1),
    archived: Literal["active", "archived", "all"] = Query(default="active"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(PredictionRun)
    if ticker:
        stmt = stmt.where(PredictionRun.ticker == ticker.strip().upper())
    if review_status:
        stmt = stmt.where(PredictionRun.review_status == review_status)
    if model_version_id:
        stmt = stmt.where(PredictionRun.model_version_id == model_version_id)

    # Track record over every scored run matching the filters, archived ones included
    record = _record(db.scalars(stmt.where(PredictionRun.actual_close.is_not(None))).all())

    if archived == "active":
        stmt = stmt.where(PredictionRun.archived_at.is_(None))
    elif archived == "archived":
        stmt = stmt.where(PredictionRun.archived_at.is_not(None))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(PredictionRun.created_at.desc(), PredictionRun.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return RunList(items=[_summary(r) for r in rows], total=total, page=page, page_size=page_size,
                   trackRecord=record)


@router.get("/runs/{run_id}", dependencies=auth)
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(PredictionRun, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    version = run.model_version
    return {"run": _summary(run), "result": {
        **run.result, "runId": run.id,
        "modelVersion": {"id": version.id, "name": version.name, "version": version.version},
    }}


@router.patch("/runs/{run_id}", response_model=RunSummary, dependencies=auth)
def update_run(run_id: int, body: RunUpdate, db: Session = Depends(get_db)):
    run = db.get(PredictionRun, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    if body.review_status is not None:
        if body.review_status not in service.REVIEW_STATUSES:
            raise HTTPException(422, f"review_status must be one of {', '.join(service.REVIEW_STATUSES)}")
        run.review_status = body.review_status
    if body.notes is not None:
        run.notes = body.notes
    if body.archived is not None and body.archived != (run.archived_at is not None):
        run.archived_at = now() if body.archived else None
    db.commit()
    return _summary(run)


@router.post("/runs/check", dependencies=auth)
def check_actuals(db: Session = Depends(get_db)):
    """Look up the real close for live runs whose forecast day has passed (archived ones too)."""
    md = market_data(db)
    due = db.scalars(select(PredictionRun).where(
        PredictionRun.source == "live",
        PredictionRun.actual_close.is_(None),
        PredictionRun.next_date < date.today(),
    ).limit(200)).all()
    updated, waiting, failed = 0, 0, []
    for run in due:
        try:
            actual = service.close_on_or_after(md.history(run.ticker, "1y").frame, run.next_date)
        except MarketDataError as exc:
            failed.append({"id": run.id, "ticker": run.ticker, "error": str(exc)})
            continue
        if actual is None:
            waiting += 1
            continue
        run.actual_close = actual
        run.actual_checked_at = now()
        updated += 1
    db.commit()
    return {"checked": len(due), "updated": updated, "waiting": waiting, "failed": failed}



class BacktestIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=15)
    market: str = Field(default="auto", max_length=15)      # "auto": S&P 500 or TSX by listing; "none": no market features
    model: Literal["Ridge regression", "Gradient boosting"] = "Ridge regression"
    years: int = Field(default=3, ge=1, le=7)
    threshold_pct: float = Field(default=0.0, ge=0, le=5)       # forecast return needed to trade, in %
    short: bool = False
    cost_bps: float = Field(default=5.0, ge=0, le=200)
    cash_rate_pct: float = Field(default=0.0, ge=0, le=20)
    refit: Literal[5, 21, 63] = 21


@router.post("/backtest", status_code=202, dependencies=auth)
def start_backtest(body: BacktestIn):
    """
    Starts replaying the model's next-day forecasts over the last `years` years as a trading rule,
    refitting on earlier data only, against holding the stock. Runs in the background (poll GET);
    not saved. Ten years of prices are fetched and saved if needed. The result also reports the
    stock's saved live forecasts as one-day trades.
    """
    try:
        ticker = validate_ticker(body.ticker)
        m = body.market.strip()
        market = None if m.lower() in ("", "none") else "auto" if m.lower() == "auto" else validate_ticker(m)
    except MarketDataError as exc:
        raise HTTPException(400, str(exc)) from exc
    if market == ticker:
        raise HTTPException(400, "Pick a market index different from the stock itself.")
    rules = bt.Rules(model=body.model, years=body.years, threshold=body.threshold_pct / 100, short=body.short,
                     cost_bps=body.cost_bps, cash_rate=body.cash_rate_pct / 100, refit=body.refit)
    try:
        return backtest_job.start(ticker, market, rules)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/backtest", dependencies=auth)
def backtest_status():
    """The running or last backtest: progress, then its result or error. Null before the first."""
    return backtest_job.current()

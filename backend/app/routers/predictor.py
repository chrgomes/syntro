"""
Admin Predictor API: next-day stock forecasts with honest evaluation, saved run history,
and scoring of past forecasts against real closes. Research tool only, admin sign-in required.

  GET    /api/admin/predictor/status            which data sources are enabled
  GET    /api/admin/predictor/demo              synthetic demo (not saved)
  GET    /api/admin/predictor/live/{ticker}     live run from Yahoo Finance (saved)
  POST   /api/admin/predictor/upload            run on uploaded CSVs (saved)
  GET    /api/admin/predictor/quote/{ticker}    latest quote (cached 30 s)
  GET    /api/admin/predictor/runs              run history + track record
  GET    /api/admin/predictor/runs/{id}         one run with its full dashboard payload
  PATCH  /api/admin/predictor/runs/{id}         review status and notes
  DELETE /api/admin/predictor/runs/{id}
  POST   /api/admin/predictor/runs/check        fill in real closes for due live runs
"""
from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AdminUser, PredictionRun, now
from ..predictor import service
from ..predictor.engine import read_csv_bytes, run_demo, run_prediction
from ..marketdata import MarketDataError, get_provider, market_data
from ..predictor.market_data import alpha_vantage_key, load_live_data
from ..security import require_admin

router = APIRouter(prefix="/api/admin/predictor", tags=["admin: predictor"])
auth = [Depends(require_admin)]

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# 2y is too short: the 12-month momentum feature uses ~252 days, leaving fewer than MIN_ROWS.
ALLOWED_PERIODS = {"3y", "5y", "10y"}


# ---------- schemas ----------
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
    forecast_price: float
    forecast_low: float
    forecast_high: float
    verdict: str
    holdout_confirmed: bool
    review_status: str
    notes: str
    actual_close: float | None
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


def _summary(run: PredictionRun) -> RunSummary:
    out = RunSummary.model_validate(run, from_attributes=True)
    out.score = service.score(run.last_close, run.forecast_price, run.forecast_low, run.forecast_high,
                              run.actual_close)
    return out


def _save(db: Session, user: AdminUser, result: dict, label: str) -> dict:
    run = PredictionRun(**service.run_fields(result, label), created_by_id=user.id)
    db.add(run)
    db.commit()
    return {**result, "runId": run.id}


# ---------- predictions ----------
@lru_cache(maxsize=1)
def _demo() -> dict:
    return {**run_demo(), "sources": ["Synthetic demo data with a planted signal"]}


@router.get("/status", dependencies=auth)
def predictor_status():
    provider = get_provider()
    return {"marketData": {"name": provider.name, "label": provider.label},
            "yahooFinance": provider.name == "yahoo", "alphaVantageSentiment": alpha_vantage_key() is not None}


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
        result = run_prediction(stock_df, market_df, "live")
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


@router.post("/upload")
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
        result = await run_in_threadpool(run_prediction, stock_df, market_df, "upload")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _save(db, user, {**result, "sources": sources}, stock.filename or "Uploaded CSV")


@router.get("/quote/{ticker}", dependencies=auth)
def quote(ticker: str):
    try:
        return get_provider().quote(ticker)
    except MarketDataError as exc:
        raise HTTPException(404, str(exc)) from exc


# ---------- history ----------
@router.get("/runs", response_model=RunList, dependencies=auth)
def list_runs(
    ticker: str | None = Query(default=None, max_length=15),
    review_status: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(PredictionRun)
    if ticker:
        stmt = stmt.where(PredictionRun.ticker == ticker.strip().upper())
    if review_status:
        stmt = stmt.where(PredictionRun.review_status == review_status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(PredictionRun.created_at.desc()).offset((page - 1) * page_size)
                      .limit(page_size)).all()
    items = [_summary(r) for r in rows]

    # Track record over every scored run matching the filters, not just this page
    scored_rows = db.scalars(stmt.where(PredictionRun.actual_close.is_not(None))).all()
    record = service.summarize_scores([{"score": _summary(r).score} for r in scored_rows])
    return RunList(items=items, total=total, page=page, page_size=page_size, trackRecord=record)


@router.get("/runs/{run_id}", dependencies=auth)
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(PredictionRun, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return {"run": _summary(run), "result": {**run.result, "runId": run.id}}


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
    db.commit()
    return _summary(run)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=auth)
def delete_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(PredictionRun, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    db.delete(run)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/runs/check", dependencies=auth)
def check_actuals(db: Session = Depends(get_db)):
    """Look up the real close for live runs whose forecast day has passed."""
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

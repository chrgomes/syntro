"""
Forecast the watchlist: one live forecast per watched stock, run in the background.

A forecast takes several seconds (the models are trained afresh each time), so a batch runs on a
worker thread and the page polls for progress. One batch at a time; its progress lives in
memory, so a restart forgets it (the saved forecasts stay). This assumes the API runs as one
process, as it does locally.

A stock is skipped, before any model is trained, when the current model version already has a
forecast from the same last close against the same market: the Performance Lab would count only
the first one anyway.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime

from sqlalchemy import select

from ..db import SessionLocal
from ..marketdata import MarketDataError, market_data
from ..models import PredictionRun, now
from .adapter import ModelVersionMismatch, ensure_version, get_predictor
from .market_data import load_live_data
from .store import save_run

PERIOD = "5y"


def market_for(ticker: str) -> str:
    """The index a stock is compared with: TSX Composite for Canadian listings, else the S&P 500."""
    return "^GSPTSE" if ticker.endswith((".TO", ".V", ".NE", ".CN")) else "SPY"


@dataclass
class Item:
    ticker: str
    market: str
    status: str = "queued"          # queued | running | saved | skipped | failed
    message: str = ""
    runId: int | None = None
    nextDate: str | None = None
    forecast: float | None = None
    lastClose: float | None = None
    direction: str | None = None
    confidence: float | None = None


@dataclass
class Batch:
    id: str
    startedAt: datetime
    items: list[Item]
    finishedAt: datetime | None = None
    error: str = ""
    _thread: threading.Thread | None = field(default=None, repr=False)

    @property
    def running(self) -> bool:
        return self.finishedAt is None

    def snapshot(self) -> dict:
        counts = {s: sum(1 for i in self.items if i.status == s)
                  for s in ("queued", "running", "saved", "skipped", "failed")}
        return {"id": self.id, "startedAt": self.startedAt.isoformat(timespec="seconds"),
                "finishedAt": self.finishedAt.isoformat(timespec="seconds") if self.finishedAt else None,
                "running": self.running, "error": self.error, "counts": counts,
                "items": [asdict(i) for i in self.items]}


_lock = threading.Lock()
_current: Batch | None = None


def current() -> dict | None:
    with _lock:
        return _current.snapshot() if _current else None


def start(tickers: list[str], user_id: int | None, *, background: bool = True) -> tuple[dict, bool]:
    """Starts a batch for these tickers, or returns the one already running. (snapshot, started)."""
    global _current
    with _lock:
        if _current and _current.running:
            return _current.snapshot(), False
        batch = Batch(id=uuid.uuid4().hex[:12], startedAt=now(),
                      items=[Item(ticker=t, market=market_for(t)) for t in dict.fromkeys(tickers)])
        _current = batch
    if background:
        batch._thread = threading.Thread(target=_run, args=(batch, user_id), name=f"batch-{batch.id}", daemon=True)
        batch._thread.start()
    else:
        _run(batch, user_id)
    return current(), True


def wait(timeout: float | None = None) -> None:
    """For tests: block until the running batch finishes."""
    thread = _current._thread if _current else None
    if thread:
        thread.join(timeout)


def _set(item: Item, **changes) -> None:
    with _lock:
        for k, v in changes.items():
            setattr(item, k, v)


def _run(batch: Batch, user_id: int | None) -> None:
    db = SessionLocal()
    try:
        try:
            version = ensure_version(db, get_predictor())
        except ModelVersionMismatch as exc:
            db.rollback()
            with _lock:
                batch.error = str(exc)
                for item in batch.items:
                    item.status, item.message = "failed", "Model version mismatch"
            return
        md = market_data(db)
        for item in batch.items:
            _set(item, status="running")
            try:
                stock, market_df, sources = load_live_data(md, item.ticker, item.market, PERIOD)
                last_date = stock.index[-1].date()
                existing = db.scalar(select(PredictionRun).where(
                    PredictionRun.ticker == item.ticker, PredictionRun.market == item.market,
                    PredictionRun.model_version_id == version.id, PredictionRun.last_date == last_date,
                ).order_by(PredictionRun.id).limit(1))
                if existing:
                    _set(item, status="skipped", runId=existing.id, nextDate=existing.next_date.isoformat(),
                         forecast=existing.forecast_price, lastClose=existing.last_close,
                         direction=existing.direction, confidence=existing.confidence,
                         message=f"Already forecast from the {last_date:%b} {last_date.day} close")
                    continue
                result = get_predictor().predict(stock, market_df, "live")
                result = {**result, "ticker": item.ticker, "market": item.market, "sources": sources}
                run, _ = save_run(db, user_id, result, item.ticker, version)
                _set(item, status="saved", runId=run.id, nextDate=run.next_date.isoformat(),
                     forecast=run.forecast_price, lastClose=run.last_close, direction=run.direction,
                     confidence=run.confidence)
            except (MarketDataError, ValueError) as exc:
                db.rollback()
                _set(item, status="failed", message=str(exc))
            except Exception as exc:  # noqa: BLE001  one bad stock mustn't stop the batch
                db.rollback()
                _set(item, status="failed", message=f"Unexpected error: {exc.__class__.__name__}")
    finally:
        db.close()
        with _lock:
            batch.finishedAt = now()

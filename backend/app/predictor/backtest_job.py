"""
Backtests run on a worker thread, one at a time, and the page polls for progress: with gradient
boosting a backtest refits dozens of models and can take a minute or more. The last result is
kept in memory until the next one starts (a restart forgets it; nothing is saved).
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select

from ..db import SessionLocal
from ..marketdata import MarketDataError, market_data
from ..models import PredictionRun
from . import backtest as bt
from .batch import market_for
from .lab import first_runs
from .market_data import load_live_data


@dataclass
class Job:
    id: str
    ticker: str
    market: str | None
    rules: bt.Rules
    started: float = field(default_factory=time.time)
    finished: float | None = None
    done: int = 0
    total: int = 0
    stage: str = "Loading prices"
    error: str = ""
    result: dict | None = None

    def snapshot(self) -> dict:
        return {"id": self.id, "ticker": self.ticker, "running": self.finished is None, "stage": self.stage,
                "done": self.done, "total": self.total, "error": self.error, "result": self.result,
                "seconds": round((self.finished or time.time()) - self.started, 1)}


_lock = threading.Lock()
_current: Job | None = None


def current() -> dict | None:
    with _lock:
        return _current.snapshot() if _current else None


def start(ticker: str, market: str | None, rules: bt.Rules) -> dict:
    """Starts a backtest. Raises RuntimeError if one is running. `market` "auto" picks the S&P 500 or the
    TSX Composite by listing; None leaves market features out."""
    global _current
    if market == "auto":
        market = market_for(ticker)
    with _lock:
        if _current and _current.finished is None:
            raise RuntimeError(f"A backtest of {_current.ticker} is still running.")
        _current = Job(id=uuid.uuid4().hex[:12], ticker=ticker, market=market, rules=rules)
        job = _current
    threading.Thread(target=_work, args=(job,), daemon=True, name=f"backtest-{job.id}").start()
    return job.snapshot()


def _progress(job: Job):
    def update(done: int, total: int) -> None:
        job.done, job.total, job.stage = done, total, "Training and testing"
    return update


def _work(job: Job) -> None:
    db = SessionLocal()
    try:
        md = market_data(db)
        stock, market, sources = load_live_data(md, job.ticker, job.market, "10y", sentiment=False)
        result = bt.run(stock, market, job.rules, _progress(job))
        runs, _ = first_runs(db.scalars(select(PredictionRun).where(PredictionRun.ticker == job.ticker,
                                                                    PredictionRun.source == "live")).all())
        job.result = {**result, "ticker": job.ticker, "market": job.market, "sources": sources,
                      "saved": bt.saved_runs(runs)}
    except (MarketDataError, ValueError) as exc:
        job.error = str(exc)
    except Exception as exc:                     # noqa: BLE001 - shown on the page instead of lost in a thread
        job.error = f"The backtest failed: {exc}"
    finally:
        db.close()
        job.finished = time.time()
        job.stage = "Done"

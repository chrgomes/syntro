"""
Runs a check of orders and alerts every SCHEDULER_INTERVAL_SECONDS on a thread inside the API.
State lives in memory, so it assumes one API process (as it runs locally); with several, each
would check, which is harmless but wasteful.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from ..config import settings
from ..db import SessionLocal
from ..marketdata import market_data
from . import checker

log = logging.getLogger("syntro.scheduler")
_stop = threading.Event()
_thread: threading.Thread | None = None
state: dict = {"running": False, "lastRun": None, "lastResult": None, "lastError": None, "nextRun": None}


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def run_once() -> dict:
    db = SessionLocal()
    try:
        result = checker.run(db, market_data(db))
        state.update(lastRun=_utc().isoformat(timespec="seconds"), lastResult=result, lastError=None)
        return result
    except Exception as exc:  # noqa: BLE001  a bad check mustn't stop the loop
        log.exception("Alert check failed")
        state.update(lastRun=_utc().isoformat(timespec="seconds"), lastError=str(exc))
        raise
    finally:
        db.close()


def _loop() -> None:
    first = 20                                  # let the API finish starting
    while not _stop.wait(first):
        first = settings.scheduler_interval
        try:
            run_once()
        except Exception:  # noqa: BLE001
            pass
        state["nextRun"] = (_utc() + timedelta(seconds=settings.scheduler_interval)).isoformat(timespec="seconds")


def start() -> None:
    global _thread
    if not settings.scheduler_enabled or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    state.update(running=True, nextRun=(_utc() + timedelta(seconds=20)).isoformat(timespec="seconds"))
    _thread = threading.Thread(target=_loop, name="alert-scheduler", daemon=True)
    _thread.start()
    log.info("Alert checks every %s seconds", settings.scheduler_interval)


def stop() -> None:
    _stop.set()
    state.update(running=False, nextRun=None)


def status() -> dict:
    return {**state, "enabled": settings.scheduler_enabled, "interval": settings.scheduler_interval}

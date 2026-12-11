"""
The market overview: how the indexes, sectors and large US and Canadian companies have moved,
from saved daily prices. A refresh fetches recent prices for the whole universe (in parallel,
from the provider) and saves them; building the overview itself reads saved prices only.

Returns use the same definitions as the market analytics (adjusted closes, against the last
saved close on or before each date), so the numbers agree across pages.
"""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PriceBar
from .stats import market_stats
from .universe import BY_TICKER, MEMBERS, SECTORS, region_of

SPARK_DAYS = 22                    # about a month of trading days
REFRESH_WORKERS = 6
REFRESH_EVERY = timedelta(minutes=15)

_refresh_lock = threading.Lock()
_refreshed_at: datetime | None = None


def tickers(watched: list[str]) -> list[str]:
    return list(dict.fromkeys([m.ticker for m in MEMBERS] + watched))


def refreshed_at() -> datetime | None:
    return _refreshed_at


def refresh(md, watched: list[str]) -> dict:
    """
    Fetches recent prices for the universe and the watchlist and saves them. One refresh at a
    time: a request that arrives while one is running waits for it, then skips its own fetch.
    """
    global _refreshed_at
    started = datetime.now(timezone.utc)
    with _refresh_lock:
        if _refreshed_at and _refreshed_at >= started:
            return {"refreshed": [], "newDays": 0, "failed": [], "skipped": True}
        result = md.refresh(tickers(watched), workers=REFRESH_WORKERS)
        _refreshed_at = datetime.now(timezone.utc)
    return result


def _sparks(db: Session, wanted: list[str]) -> dict[str, list[float]]:
    since = date.today() - timedelta(days=SPARK_DAYS * 7 // 5 + 14)
    out: dict[str, list[float]] = {t: [] for t in wanted}
    rows = db.execute(select(PriceBar.ticker, PriceBar.close).where(PriceBar.ticker.in_(wanted), PriceBar.day >= since)
                      .order_by(PriceBar.ticker, PriceBar.day))
    for ticker, close in rows:
        out[ticker].append(float(close))
    return {t: v[-SPARK_DAYS:] for t, v in out.items()}


def build(db: Session, watched: list[str]) -> dict:
    wanted = tickers(watched)
    stats = {s["ticker"]: s for s in market_stats(db, wanted, correlation=False)["stats"]}
    sparks = _sparks(db, wanted)
    watched_set = set(watched)
    rows, missing = [], []
    for t in wanted:
        s = stats.get(t)
        if s is None:
            missing.append(t)
            continue
        m = BY_TICKER.get(t)
        region = m.region if m else region_of(t)
        rows.append({
            "ticker": t, "name": m.name if m else None, "kind": m.kind if m else "stock",
            "sector": m.sector if m else None, "region": region, "currency": "CAD" if region == "CA" else "USD",
            "watched": t in watched_set, "inUniverse": m is not None,
            "lastDay": s["lastDay"], "lastClose": s["lastClose"], "returns": s["returns"],
            "high52w": s["high52w"], "low52w": s["low52w"], "fromHigh": s["fromHigh"],
            "spark": sparks.get(t, []),
        })
    last_days = [r["lastDay"] for r in rows]
    stamp = refreshed_at()
    return {
        "asOf": max(last_days) if last_days else None,
        "refreshedAt": stamp.isoformat(timespec="seconds") if stamp else None,
        "due": stamp is None or datetime.now(timezone.utc) - stamp > REFRESH_EVERY,
        "sectors": [{"key": s.key, "label": s.label, "us": s.us, "ca": s.ca} for s in SECTORS],
        "rows": rows,
        "missing": missing,
    }

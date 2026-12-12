"""
The stock screener: one row of facts per stock in the market overview's universe (large US and
Canadian companies, the indexes and sector funds), the watchlist and every holding, from saved
daily prices and the opportunity scores. The page filters and sorts the rows itself.

Facts: returns over a week to a year, distance from the 52-week high, 3-month volatility, worst
fall in a year, RSI(14), the close against its 50- and 200-day averages, the opportunity score and
the latest forecast. Stocks without saved prices are listed apart (a market refresh fetches them).
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PriceBar, SavedScreen, WatchlistItem
from . import scoring
from .indicators import rsi as rsi_series
from .stats import market_stats
from .universe import BY_TICKER, MEMBERS, SECTORS, region_of

LOOKBACK_DAYS = 330          # calendar days of closes for the 200-day average and RSI

# Ready-made screens: filters as the page understands them (min/max per fact, and flags)
PRESETS = [
    {"key": "strong", "name": "Strong score", "help": "Opportunity score of 70 or more.",
     "filters": {"scoreMin": 70}, "sort": "score"},
    {"key": "pullback", "name": "Pullback in an uptrend", "help": "Above the 200-day average, but down 5% or more over a month.",
     "filters": {"above200": True, "r1mMax": -0.05}, "sort": "r1m"},
    {"key": "oversold", "name": "Oversold", "help": "RSI below 30: a sharp recent fall.",
     "filters": {"rsiMax": 30}, "sort": "rsi"},
    {"key": "leaders", "name": "Momentum leaders", "help": "Up 20% or more over a year and within 5% of the 52-week high.",
     "filters": {"r1yMin": 0.20, "fromHighMin": -0.05}, "sort": "r1y"},
    {"key": "calm", "name": "Calm", "help": "3-month volatility under 20% a year and a worst fall in a year under 15%.",
     "filters": {"volMax": 0.20, "drawdownMin": -0.15}, "sort": "vol"},
]


def _technicals(db: Session, tickers: list[str]) -> dict[str, dict]:
    since = date.today() - timedelta(days=LOOKBACK_DAYS)
    rows = db.execute(select(PriceBar.ticker, PriceBar.day, PriceBar.close)
                      .where(PriceBar.ticker.in_(tickers), PriceBar.day >= since)
                      .order_by(PriceBar.ticker, PriceBar.day)).all()
    out: dict[str, dict] = {}
    if not rows:
        return out
    frame = pd.DataFrame(rows, columns=["ticker", "day", "close"])
    for t, g in frame.groupby("ticker"):
        c = g["close"].astype(float).reset_index(drop=True)
        last = float(c.iloc[-1])
        r = rsi_series(c).dropna()
        out[t] = {
            "rsi": float(r.iloc[-1]) if len(r) else None,
            "vs50": last / float(c.tail(50).mean()) - 1 if len(c) >= 50 else None,
            "vs200": last / float(c.tail(200).mean()) - 1 if len(c) >= 200 else None,
        }
    return out


def build(db: Session, held: dict[str, list[dict]] | None = None) -> dict:
    """held: ticker -> the portfolios holding it ([{id, name}])."""
    held = held or {}
    watched = [w.ticker for w in db.scalars(select(WatchlistItem).order_by(WatchlistItem.id))]
    wanted = list(dict.fromkeys([m.ticker for m in MEMBERS] + watched + sorted(held)))
    stats = {s["ticker"]: s for s in market_stats(db, wanted, correlation=False)["stats"]}
    have = [t for t in wanted if t in stats]
    tech = _technicals(db, have)
    scored = scoring.compute(db, have) if have else {"scores": [], "forecastFactor": {"on": False}}
    scores = {r["ticker"]: r for r in scored["scores"]}
    watched_set = set(watched)
    rows = []
    for t in have:
        s, m, k, sc = stats[t], BY_TICKER.get(t), tech.get(t, {}), scores.get(t, {})
        region = m.region if m else region_of(t)
        f = sc.get("forecast")
        rows.append({
            "ticker": t, "name": m.name if m else None, "kind": m.kind if m else "stock", "sector": m.sector if m else None,
            "region": region, "currency": "CAD" if region == "CA" else "USD",
            "watched": t in watched_set, "held": held.get(t, []),
            "lastDay": s["lastDay"], "lastClose": s["lastClose"],
            "r1w": s["returns"]["1w"], "r1m": s["returns"]["1m"], "r3m": s["returns"]["3m"],
            "ytd": s["returns"]["ytd"], "r1y": s["returns"]["1y"],
            "fromHigh": s["fromHigh"], "vol": s["volatility3m"], "drawdown": s["maxDrawdown1y"],
            "rsi": k.get("rsi"), "vs50": k.get("vs50"), "vs200": k.get("vs200"),
            "score": sc.get("score"), "band": sc.get("band"),
            "forecast": {"direction": f["direction"], "confidence": f["confidence"]} if f else None,
        })
    last_days = [r["lastDay"] for r in rows]
    return {
        "asOf": max(last_days) if last_days else None,
        "rows": rows,
        "missing": [t for t in wanted if t not in stats],
        "sectors": [{"key": s.key, "label": s.label} for s in SECTORS],
        "presets": PRESETS,
        "saved": [screen_out(s) for s in db.scalars(select(SavedScreen).order_by(SavedScreen.name))],
        "forecastCounts": scored.get("forecastFactor", {}).get("on", False),
    }


def screen_out(s: SavedScreen) -> dict:
    return {"id": s.id, "name": s.name, "filters": s.filters.get("filters", {}), "sort": s.filters.get("sort"),
            "desc": s.filters.get("desc", True)}

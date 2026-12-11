"""
Market analytics over saved daily prices, computed with DuckDB.

Prices are read from the app database (MySQL, or SQLite in tests) through SQLAlchemy and
handed to an in-memory DuckDB connection; nothing is written anywhere. Everything uses
split- and dividend-adjusted closes.

  returns      the last day (against the previous saved close), 1 week, 1, 3 and 12 months and year to date, against the last close on or
               before that calendar date (so a gap in saved prices can't skew them)
  volatility   annualized spread of daily returns over the last 3 months
  drawdown     distance from the 52-week high now, and the worst fall from a running
               peak within the last 52 weeks
  correlation  of daily returns over the last year, for each pair with 30+ shared days
"""
from __future__ import annotations

from datetime import date, timedelta

import duckdb
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PriceBar

LOOKBACK_DAYS = 400          # a year of returns plus room for the year-to-date base
MIN_SHARED_DAYS = 30         # fewer shared trading days than this: no correlation shown
MAX_GAP_DAYS = 5             # daily returns across a longer gap in saved prices are skipped

STATS_SQL = f"""
WITH daily AS (
    SELECT ticker, day, close,
           CASE WHEN day - lag(day) OVER w <= {MAX_GAP_DAYS}
                THEN ln(close / lag(close) OVER w) END AS r
    FROM bars
    WINDOW w AS (PARTITION BY ticker ORDER BY day)
),
latest AS (
    SELECT ticker, max(day) AS last_day, arg_max(close, day) AS last_close, min(day) AS first_day,
           count(*) AS days
    FROM bars GROUP BY ticker
),
year_window AS (
    SELECT d.ticker, d.close,
           max(d.close) OVER (PARTITION BY d.ticker ORDER BY d.day
                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS peak
    FROM daily d JOIN latest l USING (ticker)
    WHERE d.day > l.last_day - INTERVAL 1 YEAR
)
SELECT
    l.ticker, l.last_day, l.last_close, l.first_day, l.days,
    {", ".join(
        f"CASE WHEN l.first_day <= l.last_day - INTERVAL {interval} THEN "
        f"l.last_close / arg_max(d.close, d.day) FILTER (WHERE d.day <= l.last_day - INTERVAL {interval}) - 1 "
        f"END AS {name}"
        for name, interval in (("ret_1w", "7 DAY"), ("ret_1m", "1 MONTH"), ("ret_3m", "3 MONTH"),
                               ("ret_1y", "1 YEAR"))
    )},
    CASE WHEN l.days > 1 THEN
        l.last_close / arg_max(d.close, d.day) FILTER (WHERE d.day < l.last_day) - 1
    END AS ret_1d,
    CASE WHEN l.first_day < date_trunc('year', l.last_day) THEN
        l.last_close / arg_max(d.close, d.day) FILTER (WHERE d.day < date_trunc('year', l.last_day)) - 1
    END AS ret_ytd,
    stddev_samp(d.r) FILTER (WHERE d.day > l.last_day - INTERVAL 3 MONTH) * sqrt(252) AS vol_3m,
    count(d.r) FILTER (WHERE d.day > l.last_day - INTERVAL 3 MONTH) AS vol_days,
    max(d.close) FILTER (WHERE d.day > l.last_day - INTERVAL 1 YEAR) AS high_52w,
    min(d.close) FILTER (WHERE d.day > l.last_day - INTERVAL 1 YEAR) AS low_52w,
    (SELECT min(y.close / y.peak) - 1 FROM year_window y WHERE y.ticker = l.ticker) AS max_drawdown_1y
FROM daily d JOIN latest l USING (ticker)
GROUP BY l.ticker, l.last_day, l.last_close, l.first_day, l.days
"""

CORRELATION_SQL = f"""
WITH r AS (
    SELECT ticker, day,
           CASE WHEN day - lag(day) OVER w <= {MAX_GAP_DAYS}
                THEN close / lag(close) OVER w - 1 END AS r
    FROM bars
    WINDOW w AS (PARTITION BY ticker ORDER BY day)
),
recent AS (
    SELECT * FROM r WHERE r IS NOT NULL AND day > (SELECT max(day) FROM bars) - INTERVAL 1 YEAR
)
SELECT a.ticker AS a, b.ticker AS b, corr(a.r, b.r) AS corr, count(*) AS days
FROM recent a JOIN recent b ON a.day = b.day AND a.ticker < b.ticker
GROUP BY a.ticker, b.ticker
"""


def _bars(db: Session, tickers: list[str]) -> pd.DataFrame:
    since = date.today() - timedelta(days=LOOKBACK_DAYS)
    rows = db.execute(select(PriceBar.ticker, PriceBar.day, PriceBar.close)
                      .where(PriceBar.ticker.in_(tickers), PriceBar.day >= since)).all()
    frame = pd.DataFrame(rows, columns=["ticker", "day", "close"])
    frame["day"] = pd.to_datetime(frame["day"]).dt.date
    frame["close"] = frame["close"].astype(float)
    return frame


def _num(value) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def market_stats(db: Session, tickers: list[str], correlation: bool = True) -> dict:
    """Per-ticker stats and (unless turned off) the correlation matrix, for tickers in the order given."""
    tickers = list(dict.fromkeys(tickers))
    empty = {"stats": [], "correlation": {"tickers": [], "matrix": [], "days": []}}
    if not tickers:
        return empty
    bars = _bars(db, tickers)
    if bars.empty:
        return empty

    con = duckdb.connect()
    try:
        con.register("bars", bars)
        stats = {row["ticker"]: row for row in con.execute(STATS_SQL).df().to_dict("records")}
        pairs = con.execute(CORRELATION_SQL).df().to_dict("records") if correlation else []
    finally:
        con.close()

    out = []
    for t in tickers:
        s = stats.get(t)
        if s is None:
            continue
        out.append({
            "ticker": t,
            "lastDay": pd.Timestamp(s["last_day"]).date().isoformat(),
            "lastClose": _num(s["last_close"]),
            "savedDays": int(s["days"]),
            "returns": {k: _num(s[f"ret_{k}"]) for k in ("1d", "1w", "1m", "3m", "ytd", "1y")},
            # Volatility needs a few weeks of daily returns to mean anything
            "volatility3m": _num(s["vol_3m"]) if int(s["vol_days"] or 0) >= 20 else None,
            "high52w": _num(s["high_52w"]),
            "low52w": _num(s["low_52w"]),
            "fromHigh": (_num(s["last_close"]) / _num(s["high_52w"]) - 1) if _num(s["high_52w"]) else None,
            "maxDrawdown1y": _num(s["max_drawdown_1y"]),
        })

    if not correlation:
        return {"stats": out, "correlation": None}
    shown = [s["ticker"] for s in out]
    lookup = {(p["a"], p["b"]): p for p in pairs}
    matrix, days = [], []
    for a in shown:
        row_c, row_d = [], []
        for b in shown:
            if a == b:
                row_c.append(1.0)
                row_d.append(None)
                continue
            p = lookup.get((a, b)) or lookup.get((b, a))
            ok = p is not None and int(p["days"]) >= MIN_SHARED_DAYS
            row_c.append(_num(p["corr"]) if ok else None)
            row_d.append(int(p["days"]) if p is not None else 0)
        matrix.append(row_c)
        days.append(row_d)
    return {"stats": out, "correlation": {"tickers": shown, "matrix": matrix, "days": days}}

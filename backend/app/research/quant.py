"""
Risk numbers and full tearsheet reports, computed with QuantStats (Apache-2.0).

  risk_metrics   Sharpe, Sortino, beta and win rate over the last year of saved daily closes,
                 and CAGR over saved history up to five years. Saved prices only, no network.
  tearsheet_html a QuantStats HTML report for one ticker against the first benchmark (SPY by
                 default): five years of prices, fetched and saved, or saved ones if Yahoo fails.

All returns are simple daily returns of adjusted closes, with no risk-free rate, annualized over
252 trading days. QuantStats draws its charts with matplotlib, so it is imported lazily (it is
slow to import) on the non-GUI backend, and reports are built one at a time (pyplot keeps global
state and isn't thread-safe).
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import warnings
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..marketdata import MarketDataError, market_data, validate_ticker
from ..models import PriceBar

MIN_RISK_DAYS = 60           # fewer daily returns than this in the last year: no risk numbers
MIN_CAGR_DAYS = 250          # about a year of history before a growth rate means anything
MIN_REPORT_DAYS = 120        # a report needs a few months of prices
CAGR_YEARS = 5
MAX_GAP_DAYS = 5             # a return across a longer gap in saved prices is skipped

_report_lock = threading.Lock()
_FAVICON = re.compile(r'<link[^>]*rel="?(?:shortcut )?icon"?[^>]*>', re.IGNORECASE)
_ONLOAD = re.compile(r'(<body[^>]*?)\s+onload="[^"]*"', re.IGNORECASE)
_TITLE = re.compile(r"<title>.*?</title>", re.IGNORECASE | re.DOTALL)
# The report opens from the app's own origin, so it may run nothing: inline styles and SVG only.
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"


class ReportError(Exception):
    """Not enough price history to build a report."""


def _qs():
    import matplotlib
    matplotlib.use("Agg")
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    import quantstats as qs
    return qs


def _num(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(value) or value in (float("inf"), float("-inf")) else value


def _saved_closes(db: Session, tickers: list[str], since: date) -> dict[str, pd.Series]:
    rows = db.execute(select(PriceBar.ticker, PriceBar.day, PriceBar.close)
                      .where(PriceBar.ticker.in_(tickers), PriceBar.day >= since)
                      .order_by(PriceBar.ticker, PriceBar.day)).all()
    out: dict[str, list] = {}
    for t, d, c in rows:
        out.setdefault(t, []).append((pd.Timestamp(d), float(c)))
    return {t: pd.Series([c for _, c in v], index=pd.DatetimeIndex([d for d, _ in v]), name=t)
            for t, v in out.items()}


def _returns(closes: pd.Series) -> pd.Series:
    """Daily returns, skipping any across a long gap in saved prices."""
    r = closes.pct_change()
    gaps = closes.index.to_series().diff().dt.days > MAX_GAP_DAYS
    return r[~gaps.values].dropna()


def _cagr(closes: pd.Series) -> tuple[float | None, str | None]:
    """Compound yearly growth over the saved span, by calendar time (gaps don't shrink it)."""
    if len(closes) < MIN_CAGR_DAYS:
        return None, None
    years = (closes.index[-1] - closes.index[0]).days / 365.25
    if years <= 0 or closes.iloc[0] <= 0:
        return None, None
    return _num((closes.iloc[-1] / closes.iloc[0]) ** (1 / years) - 1), closes.index[0].date().isoformat()


def risk_metrics(db: Session, tickers: list[str], benchmark: str | None) -> dict[str, dict]:
    """Risk numbers per ticker, from saved prices. Beta is against `benchmark` (None for itself)."""
    tickers = list(dict.fromkeys(tickers))
    if not tickers:
        return {}
    since = date.today() - timedelta(days=int(365.25 * CAGR_YEARS) + 7)
    closes = _saved_closes(db, list(dict.fromkeys(tickers + ([benchmark] if benchmark else []))), since)
    qs = _qs()

    def year_returns(series: pd.Series) -> pd.Series:
        return _returns(series[series.index > series.index[-1] - pd.DateOffset(years=1)])

    bench_r = year_returns(closes[benchmark]) if benchmark in closes else None
    out: dict[str, dict] = {}
    for t in tickers:
        series = closes.get(t)
        if series is None or len(series) < 2:
            continue
        cagr, since_day = _cagr(series)
        m = {"sharpe1y": None, "sortino1y": None, "beta1y": None, "winRate1y": None,
             "riskDays": 0, "cagr": cagr, "cagrSince": since_day}
        r = year_returns(series)
        if len(r) >= MIN_RISK_DAYS:
            m.update(riskDays=len(r),
                     sharpe1y=_num(qs.stats.sharpe(r)),
                     sortino1y=_num(qs.stats.sortino(r)),
                     winRate1y=_num(qs.stats.win_rate(r)))
            if bench_r is not None and t != benchmark:
                both = pd.concat([r, bench_r], axis=1, join="inner").dropna()
                if len(both) >= MIN_RISK_DAYS:
                    m["beta1y"] = _num(qs.stats.greeks(both.iloc[:, 0], both.iloc[:, 1])["beta"])
            elif t == benchmark:
                m["beta1y"] = 1.0
        out[t] = m
    return out


def _closes(frame: pd.DataFrame) -> pd.Series:
    s = frame["Close"].astype(float).dropna()
    idx = pd.to_datetime(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    s.index = idx.normalize()
    return s[~s.index.duplicated(keep="last")].sort_index()


def _clean(html: str, title: str) -> str:
    """Drop what the template loads or runs (an icon from qtpylib.io, a body onload hook)."""
    html = _ONLOAD.sub(r"\1", _FAVICON.sub("", html))
    html = _TITLE.sub(lambda _: f"<title>{title} · SYNTRO report</title>", html, count=1)
    return html.replace("<head>", f'<head>\n    <meta http-equiv="Content-Security-Policy" content="{CSP}">', 1)


def tearsheet_html(db: Session, ticker: str, benchmark: str | None) -> tuple[str, dict]:
    """A full QuantStats report as one HTML page, and a note of what went into it."""
    ticker = validate_ticker(ticker)
    md = market_data(db)
    h = md.history(ticker, f"{CAGR_YEARS}y")           # raises MarketDataError if nothing at all
    closes = _closes(h.frame)
    if len(closes) < MIN_REPORT_DAYS:
        raise ReportError(f"{ticker} has only {len(closes)} days of prices; a report needs {MIN_REPORT_DAYS}.")
    returns = _returns(closes).rename(ticker)

    bench_returns, bench_note = None, None
    if benchmark and benchmark != ticker:
        try:
            bh = md.history(benchmark, f"{CAGR_YEARS}y")
            bench_returns = _returns(_closes(bh.frame)).rename(benchmark)
            bench_note = benchmark
        except MarketDataError:
            bench_note = None                       # report without a comparison rather than fail

    title = f"{ticker} vs {bench_note}" if bench_note else ticker
    qs = _qs()
    with _report_lock:
        fd, path = tempfile.mkstemp(suffix=".html")
        os.close(fd)
        try:
            import matplotlib.pyplot as plt
            with warnings.catch_warnings():         # library-internal deprecation noise
                warnings.simplefilter("ignore")
                qs.reports.html(returns, benchmark=bench_returns, output=path, title=title,
                                download_filename=f"{ticker}-report.html", strategy_title=ticker,
                                benchmark_title=bench_note)
            plt.close("all")
            with open(path, encoding="utf-8") as f:
                html = f.read()
        finally:
            os.unlink(path)
    html = _clean(html, title)
    return html, {"ticker": ticker, "benchmark": bench_note, "source": h.source, "stale": h.stale,
                  "first": closes.index[0].date().isoformat(), "last": closes.index[-1].date().isoformat()}

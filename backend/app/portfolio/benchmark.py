"""
A portfolio against a benchmark, with no database or network access.

Two comparisons, both in the portfolio's base currency:

- Time-weighted return: each day's gain on what the portfolio held, chained, so deposits and
  withdrawals don't count as performance. It's how funds report, and fair against an index.
- The same money in the benchmark: every deposit buys the benchmark on its day and every withdrawal
  sells it, so the end values compare what this portfolio did with what an index fund would have
  done with the same money at the same times.

Cash below zero (buys entered without the deposits that paid for them) counts as money put in when
it's spent and taken out when it comes back, so a ledger of trades alone still compares.

The benchmark's closes are adjusted for dividends (dividends reinvested). The portfolio's own value
should use closes before dividends, with dividends counted when the ledger records them; the caller
passes those (see `unadjust`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252
PERIODS = (("1m", "1 month", 1), ("3m", "3 months", 3), ("ytd", "Year to date", None), ("1y", "1 year", 12),
           ("3y", "3 years", 36), ("5y", "5 years", 60))
MAX_POINTS = 400
CHOICES = (                                        # offered in the page; any US or Canadian ticker works
    ("XIU.TO", "S&P/TSX 60 (XIU)"), ("XIC.TO", "S&P/TSX Composite (XIC)"), ("SPY", "S&P 500 (SPY)"),
    ("QQQ", "Nasdaq-100 (QQQ)"), ("VT", "World stocks (VT)"), ("VBAL.TO", "Balanced 60/40 (VBAL)"),
)
DEFAULT = {"CAD": "XIU.TO", "USD": "SPY"}


def unadjust(adjusted: pd.Series, dividends: pd.Series) -> pd.Series:
    """
    Closes before dividend adjustment, from dividend-adjusted closes and the dividends per share
    (on the same split basis) indexed by ex-date. Each ex-date scales every earlier close by
    1 - dividend / close the day before; this undoes that, from the latest ex-date back.
    """
    if adjusted.empty or dividends is None or dividends.empty:
        return adjusted
    raw = adjusted.astype(float).copy()
    factor = 1.0
    for ex, d in dividends[dividends > 0].sort_index(ascending=False).items():
        before = adjusted.index < ex
        if not before.any():
            continue
        prev = adjusted[before].iloc[-1] / factor + d     # the raw close the day before the ex-date
        if prev <= d:
            continue
        factor *= 1 - d / prev
        raw[before] = adjusted[before] / factor
    return raw


def flows(hist: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """(value, money in) per day, with cash below zero counted as money put in."""
    short = (-hist["cash"]).clip(lower=0)
    return hist["value"] + short, hist["netDeposits"] + short


def daily_returns(value: pd.Series, money_in: pd.Series) -> pd.Series:
    """Time-weighted daily returns: the day's change less money put in, over the day before's value.
    Days before the portfolio holds anything are left out."""
    flow = money_in.diff().fillna(money_in.iloc[0])
    prev = value.shift(1)
    r = (value - flow) / prev - 1
    r[(prev <= 1e-6) | prev.isna()] = np.nan
    start = value[value > 1e-6].index
    if start.empty:
        return pd.Series(dtype=float)
    r = r[r.index > start[0]]
    return r.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def same_money(price: pd.Series, money_in: pd.Series) -> pd.Series:
    """Value of buying the benchmark with each day's money in (selling it for money out)."""
    flow = money_in.diff().fillna(money_in.iloc[0])
    units = (flow / price).cumsum().clip(lower=0)
    return units * price


def _cum(r: pd.Series) -> float:
    return float((1 + r).prod() - 1)


def _annual(total: float, days: int) -> float | None:
    years = days / 365.25
    return (1 + total) ** (1 / years) - 1 if years >= 1 and total > -1 else None


def _drawdown(r: pd.Series) -> float:
    idx = (1 + r).cumprod()
    return float((idx / idx.cummax() - 1).min()) if len(idx) else 0.0


def _start_of(period: str, months: int | None, end: pd.Timestamp) -> pd.Timestamp:
    if months is None:
        return pd.Timestamp(end.year, 1, 1)
    return end - pd.DateOffset(months=months)


def compare(hist: pd.DataFrame, bench: pd.Series, ticker: str, name: str) -> dict:
    """
    `hist`: the portfolio's daily value, cash and net deposits (engine.history), in its base
    currency. `bench`: the benchmark's dividend-adjusted closes in the same currency.
    """
    empty = {"ticker": ticker, "name": name, "periods": [], "stats": None, "curve": [], "sameMoney": None,
             "start": None, "end": None}
    if hist.empty:
        return empty
    price = bench.reindex(bench.index.union(hist.index)).ffill().reindex(hist.index)
    value, money_in = flows(hist)
    rp = daily_returns(value, money_in)
    if rp.empty:
        return empty
    price = price[price.index >= rp.index[0] - pd.Timedelta(days=10)]
    rb = price.pct_change(fill_method=None).reindex(rp.index)
    known = rb.notna()
    if not known.any():
        return {**empty, "error": f"No saved prices for {ticker} over this period."}
    first = rb[known].index[0]
    rp, rb = rp[rp.index >= first], rb[rb.index >= first].fillna(0.0)
    start, end = rp.index[0] - pd.offsets.BDay(1), rp.index[-1]

    periods = []
    for key, label, months in PERIODS:
        lo = _start_of(key, months, end)
        if lo < start:
            continue
        a, b = rp[rp.index > lo], rb[rb.index > lo]
        pa, pb = _cum(a), _cum(b)
        periods.append({"key": key, "label": label, "portfolio": pa, "benchmark": pb, "difference": pa - pb})
    days = (end - start).days
    pa, pb = _cum(rp), _cum(rb)
    periods.append({"key": "all", "label": "Since the start", "portfolio": pa, "benchmark": pb, "difference": pa - pb,
                    "portfolioYearly": _annual(pa, days), "benchmarkYearly": _annual(pb, days)})

    stats = None
    if len(rp) >= 20:
        var_b = float(rb.var())
        stats = {
            "volatility": float(rp.std() * np.sqrt(TRADING_DAYS)),
            "benchmarkVolatility": float(rb.std() * np.sqrt(TRADING_DAYS)),
            "drawdown": _drawdown(rp), "benchmarkDrawdown": _drawdown(rb),
            "beta": float(rp.cov(rb) / var_b) if var_b > 0 else None,
            "correlation": float(rp.corr(rb)) if rp.std() > 0 and rb.std() > 0 else None,
            "days": len(rp),
        }

    sel = value.index >= start
    same = same_money(price[sel].ffill().bfill(), money_in[sel])
    same_money_out = {"portfolio": float(value.iloc[-1]), "benchmark": float(same.iloc[-1]),
                      "moneyIn": float(money_in.iloc[-1]), "difference": float(value.iloc[-1] - same.iloc[-1])}

    ia, ib = (1 + rp).cumprod(), (1 + rb).cumprod()
    idx = pd.DatetimeIndex([start]).append(rp.index)
    ia = pd.concat([pd.Series([1.0], index=[start]), ia])
    ib = pd.concat([pd.Series([1.0], index=[start]), ib])
    step = max(1, int(np.ceil(len(idx) / MAX_POINTS)))
    keep = list(range(0, len(idx), step))
    if keep[-1] != len(idx) - 1:
        keep.append(len(idx) - 1)
    curve = [{"date": idx[i].strftime("%Y-%m-%d"), "strategy": float(ia.iloc[i]), "hold": float(ib.iloc[i])} for i in keep]
    return {"ticker": ticker, "name": name, "periods": periods, "stats": stats, "curve": curve,
            "sameMoney": same_money_out, "start": start.date().isoformat(), "end": end.date().isoformat()}


def name_of(ticker: str) -> str:
    return dict(CHOICES).get(ticker, ticker)


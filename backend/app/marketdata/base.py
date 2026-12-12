"""The market data provider interface, shared errors, ticker validation and a small TTL cache."""
from __future__ import annotations

import re
import threading
import time
from typing import Protocol, runtime_checkable

import pandas as pd

TICKER_RE = re.compile(r"^[A-Za-z0-9.\-^=]{1,15}$")
PERIODS = ("1mo", "3mo", "6mo", "1y", "2y", "3y", "5y", "10y")


class MarketDataError(ValueError):
    """Raised for bad tickers or provider failures; the message is shown to the admin."""


def validate_ticker(ticker: str) -> str:
    ticker = (ticker or "").strip().upper()
    if not TICKER_RE.match(ticker):
        raise MarketDataError(f"'{ticker}' doesn't look like a valid ticker symbol.")
    return ticker


@runtime_checkable
class MarketDataProvider(Protocol):
    """
    A source of daily prices, quotes and earnings. Implementations must not touch the
    database: MarketDataService saves what they return.
    """

    name: str          # short id stored with each price bar, e.g. "yahoo"
    label: str         # shown to the admin, e.g. "Yahoo Finance"

    def history(self, ticker: str, period: str) -> pd.DataFrame:
        """
        Daily split- and dividend-adjusted bars, oldest first, indexed by a tz-naive
        normalized DatetimeIndex named Date. Columns: Close, and when available Open,
        High, Low, Volume. Raises MarketDataError when there is no data.
        """
        ...

    def quote(self, ticker: str) -> dict:
        """{ticker, price, previousClose, change, changePct, currency, asOf}."""
        ...

    def earnings_surprises(self, ticker: str) -> pd.Series:
        """EPS surprise fractions indexed by the day the market could react; empty if none."""
        ...

    def actions(self, ticker: str) -> pd.DataFrame:
        """
        Dividends and stock splits, oldest first, indexed by ex-date (tz-naive, normalized, named
        Date). Columns: Dividends (cash per share, adjusted for later splits as the prices are; 0
        on split days) and Splits (new shares per old share; 0 on dividend days). Empty when there
        are none. Raises MarketDataError when the provider fails.
        """
        ...

    def calendar(self, ticker: str) -> dict:
        """
        Upcoming events as the provider announces them: {earnings: [dates], epsAverage, epsLow,
        epsHigh, revenueAverage, exDividend, dividendDate}. Dates are `date`s or None; the
        dividend dates can be the latest past ones. Empty values for funds and when there are none.
        Raises MarketDataError when the provider fails.
        """
        ...

    def profile(self, ticker: str) -> dict:
        """
        What the company or fund is: {ticker, name, type, sector, industry, exchange, country,
        currency, website, summary, employees, marketCap, trailingPE, forwardPE, dividendYield,
        beta, averageVolume}. Any field may be None. Raises MarketDataError when there is none.
        """
        ...


class TTLCache:
    """Thread-safe in-memory cache, to stay polite to providers between requests."""

    def __init__(self) -> None:
        self._data: dict[tuple, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, key: tuple, ttl: int, fetch):
        now = time.time()
        with self._lock:
            hit = self._data.get(key)
            if hit and now - hit[0] < ttl:
                return hit[1]
        value = fetch()
        with self._lock:
            self._data[key] = (now, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


ACTION_COLUMNS = ["Dividends", "Splits"]


def empty_actions() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype=float) for c in ACTION_COLUMNS},
                        index=pd.DatetimeIndex([], name="Date"))


def normalize_index(df: pd.DataFrame) -> pd.DataFrame:
    idx = pd.to_datetime(df.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    df = df.copy()
    df.index = idx.normalize()
    df.index.name = "Date"
    return df[~df.index.duplicated(keep="last")].sort_index()


def empty_calendar() -> dict:
    return {"earnings": [], "epsAverage": None, "epsLow": None, "epsHigh": None, "revenueAverage": None,
            "exDividend": None, "dividendDate": None}

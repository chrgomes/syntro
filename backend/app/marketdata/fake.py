"""
Offline provider with synthetic prices: used by the tests, and for working without a
network (MARKET_DATA_PROVIDER=fake). Every ticker gets its own repeatable random walk
ending on the last business day. Never use it for real research.
"""
from __future__ import annotations

import zlib
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .base import ACTION_COLUMNS, MarketDataError, empty_actions, empty_calendar, normalize_index, validate_ticker

PERIOD_DAYS = {"1mo": 21, "3mo": 63, "6mo": 126, "1y": 252, "2y": 504, "3y": 756, "5y": 1260, "10y": 2520}


class FakeProvider:
    name = "fake"
    label = "Synthetic test data"

    def __init__(self, frames: dict[str, pd.DataFrame] | None = None, end: str | None = None,
                 actions: dict[str, pd.DataFrame] | None = None, calendars: dict[str, dict] | None = None) -> None:
        self.frames = {k.upper(): v for k, v in (frames or {}).items()}
        self.action_frames = {k.upper(): v for k, v in (actions or {}).items()}   # none unless given
        self.calendars = {k.upper(): v for k, v in (calendars or {}).items()}     # none unless given
        self.end = pd.Timestamp(end) if end else None
        self.down = False          # set True to simulate an outage
        self.calls: list[tuple] = []

    def _check(self, ticker: str) -> str:
        ticker = validate_ticker(ticker)
        if self.down:
            raise MarketDataError(f"{self.label} is unavailable (simulated outage).")
        if ticker.startswith("BAD"):
            raise MarketDataError(f"No price data found for {ticker}.")
        return ticker

    def _walk(self, ticker: str, days: int) -> pd.DataFrame:
        end = self.end or pd.offsets.BDay().rollback(pd.Timestamp.today().normalize())   # last weekday, not next
        idx = pd.bdate_range(end=end, periods=days, name="Date")
        rng = np.random.default_rng(zlib.crc32(ticker.encode()))
        start = 20 + (zlib.crc32(ticker.encode()) % 300)
        close = start * np.exp(np.cumsum(rng.normal(0.0003, 0.015, days)))
        spread = np.abs(rng.normal(0, 0.008, days))
        open_ = close * (1 + rng.normal(0, 0.004, days))
        return pd.DataFrame({
            "Open": open_,
            "High": np.maximum(open_, close) * (1 + spread),
            "Low": np.minimum(open_, close) * (1 - spread),
            "Close": close,
            "Volume": rng.integers(1_000_000, 5_000_000, days).astype(float),
        }, index=idx)

    def history(self, ticker: str, period: str) -> pd.DataFrame:
        ticker = self._check(ticker)
        self.calls.append(("history", ticker, period))
        if ticker in self.frames:
            return self.frames[ticker]
        return self._walk(ticker, PERIOD_DAYS.get(period, 1260))

    def quote(self, ticker: str) -> dict:
        ticker = self._check(ticker)
        self.calls.append(("quote", ticker))
        closes = self.history(ticker, "1mo")["Close"]
        price, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
        return {
            "ticker": ticker, "price": price, "previousClose": prev, "change": price - prev,
            "changePct": price / prev - 1, "currency": "USD",
            "asOf": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    def earnings_surprises(self, ticker: str) -> pd.Series:
        self._check(ticker)
        return pd.Series(dtype=float)

    def actions(self, ticker: str) -> pd.DataFrame:
        ticker = self._check(ticker)
        self.calls.append(("actions", ticker))
        frame = self.action_frames.get(ticker)
        if frame is None or frame.empty:
            return empty_actions()
        frame = frame.copy()
        for c in ACTION_COLUMNS:
            if c not in frame:
                frame[c] = 0.0
        return normalize_index(frame[ACTION_COLUMNS].astype(float).fillna(0.0))

    def calendar(self, ticker: str) -> dict:
        ticker = self._check(ticker)
        self.calls.append(("calendar", ticker))
        return {**empty_calendar(), **self.calendars.get(ticker, {})}

    def profile(self, ticker: str) -> dict:
        ticker = self._check(ticker)
        self.calls.append(("profile", ticker))
        cad = ticker.endswith((".TO", ".V", ".NE", ".CN"))
        return {
            "ticker": ticker, "name": f"{ticker} (synthetic)", "type": "equity", "sector": "Technology",
            "industry": "Software", "exchange": "Toronto" if cad else "NasdaqGS", "country": "Canada" if cad else "United States",
            "currency": "CAD" if cad else "USD", "website": None, "summary": "Synthetic test company.",
            "employees": 1000.0, "marketCap": 5e10, "trailingPE": 25.0, "forwardPE": 20.0,
            "dividendYield": 0.01, "beta": 1.1, "averageVolume": 2e6,
        }

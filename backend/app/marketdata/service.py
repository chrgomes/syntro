"""
MarketDataService: the one way the app reads market data.

It asks the configured provider, saves every daily bar it gets back to `price_bars`, and
when the provider fails it falls back to the bars already saved, saying so in the source
label. Quotes and earnings pass straight through (the provider caches them in memory).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from dataclasses import dataclass
from datetime import date, datetime

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import PriceBar, now
from .base import MarketDataError, MarketDataProvider, validate_ticker

PERIOD_OFFSETS = {
    "1mo": pd.DateOffset(months=1), "3mo": pd.DateOffset(months=3), "6mo": pd.DateOffset(months=6),
    "1y": pd.DateOffset(years=1), "2y": pd.DateOffset(years=2), "3y": pd.DateOffset(years=3),
    "5y": pd.DateOffset(years=5), "10y": pd.DateOffset(years=10),
}
_COLUMNS = {"Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"}


@dataclass
class History:
    frame: pd.DataFrame
    source: str          # human-readable, shown under results
    stale: bool = False  # True when served from saved bars because the provider failed


def _num(value) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


_rebased: dict[str, date] = {}      # ticker -> latest event its saved closes were brought up to, this process


def refresh_period(saved: dict | None) -> str:
    """
    Shortest period that reaches back past the last saved day, so refreshes leave no gaps. With
    little or nothing saved, two years: enough for a full 1-year return and the 200-day average.
    """
    if not saved or saved["days"] < 260:
        return "2y"
    behind = (date.today() - saved["last"]).days
    for period, days in (("1mo", 25), ("3mo", 85), ("6mo", 175)):
        if behind <= days:
            return period
    return "1y" if behind <= 350 else "2y"


class MarketDataService:
    def __init__(self, db: Session, provider: MarketDataProvider) -> None:
        self.db = db
        self.provider = provider

    # ------------------------------------------------------------ history
    def history(self, ticker: str, period: str = "5y", *, fallback: bool = True) -> History:
        ticker = validate_ticker(ticker)
        try:
            frame = self.provider.history(ticker, period)
        except MarketDataError as exc:
            if not fallback:
                raise
            start = (pd.Timestamp.today().normalize() - PERIOD_OFFSETS.get(period, PERIOD_OFFSETS["5y"])).date()
            saved = self.stored(ticker, start)
            if saved.empty:
                raise
            last = saved.index[-1].date().isoformat()
            return History(saved, f"Saved {self.provider.label} prices for {ticker} up to {last} "
                                  f"({self.provider.label} unavailable: {exc})", stale=True)
        self.save(ticker, frame)
        return History(frame, f"{self.provider.label} daily prices for {ticker}")

    def save(self, ticker: str, frame: pd.DataFrame) -> int:
        """Insert new days and overwrite changed ones. Returns the number of new days."""
        ticker = validate_ticker(ticker)
        if frame is None or frame.empty:
            return 0
        for attempt in range(2):
            try:
                added = self._upsert(ticker, frame)
                self.db.commit()
                return added
            except IntegrityError:
                # Another request saved the same days at the same moment: retry once on top of it.
                self.db.rollback()
                if attempt:
                    raise
        return 0

    def _upsert(self, ticker: str, frame: pd.DataFrame) -> int:
        days = [ts.date() for ts in pd.to_datetime(frame.index)]
        existing = {b.day: b for b in self.db.scalars(select(PriceBar).where(
            PriceBar.ticker == ticker, PriceBar.day >= min(days), PriceBar.day <= max(days)))}
        stamp, added = now(), 0
        records = frame.to_dict("records")
        for day, rec in zip(days, records):
            values = {col: _num(rec.get(name)) for name, col in _COLUMNS.items()}
            if values["close"] is None:
                continue
            bar = existing.get(day)
            if bar is None:
                self.db.add(PriceBar(ticker=ticker, day=day, source=self.provider.name, fetched_at=stamp, **values))
                added += 1
            elif any(getattr(bar, k) != v for k, v in values.items()):
                for k, v in values.items():
                    setattr(bar, k, v)
                bar.source, bar.fetched_at = self.provider.name, stamp
        return added

    def stored(self, ticker: str, start: date | None = None) -> pd.DataFrame:
        """Saved bars for a ticker, oldest first, in the same shape providers return."""
        stmt = select(PriceBar).where(PriceBar.ticker == validate_ticker(ticker))
        if start:
            stmt = stmt.where(PriceBar.day >= start)
        bars = self.db.scalars(stmt.order_by(PriceBar.day)).all()
        if not bars:
            return pd.DataFrame(columns=list(_COLUMNS)).rename_axis("Date")
        frame = pd.DataFrame(
            [{name: getattr(b, col) for name, col in _COLUMNS.items()} for b in bars],
            index=pd.DatetimeIndex([pd.Timestamp(b.day) for b in bars], name="Date"),
        )
        return frame.astype(float)

    def rebase(self, ticker: str, events: pd.DataFrame) -> bool:
        """
        Saved closes are adjusted for the dividends and splits known when they were fetched; a later
        refresh only rewrites recent days. When the latest event in `events` (actions()) came after
        some earlier day was fetched, fetch the whole saved range again so every close is on the same
        basis. Returns whether it did. Once per event per process.
        """
        if events is None or events.empty:
            return False
        ticker = validate_ticker(ticker)
        last = events.index.max().date()
        if _rebased.get(ticker) == last:
            return False
        stale = self.db.scalar(select(func.min(PriceBar.day)).where(
            PriceBar.ticker == ticker, PriceBar.day < last, PriceBar.fetched_at < datetime(last.year, last.month, last.day)))
        _rebased[ticker] = last
        if stale is None:
            return False
        period = "10y" if (date.today() - stale).days > 5 * 365 - 10 else "5y"
        try:
            self.save(ticker, self.provider.history(ticker, period))
        except MarketDataError:
            _rebased.pop(ticker, None)
            return False
        return True

    def coverage(self, tickers: list[str]) -> dict[str, dict]:
        """{ticker: {days, first, last}} for saved bars."""
        if not tickers:
            return {}
        rows = self.db.execute(
            select(PriceBar.ticker, func.count(), func.min(PriceBar.day), func.max(PriceBar.day))
            .where(PriceBar.ticker.in_(tickers)).group_by(PriceBar.ticker)
        ).all()
        return {t: {"days": n, "first": first, "last": last} for t, n, first, last in rows}

    def refresh(self, tickers: list[str], workers: int = 4) -> dict:
        """
        Fetches recent bars for these tickers (in parallel, from the provider only) and saves them.
        Each fetch reaches back past its last saved day, so refreshes leave no gaps.
        """
        tickers = list(dict.fromkeys(tickers))
        coverage = self.coverage(tickers)
        periods = {t: refresh_period(coverage.get(t)) for t in tickers}

        def fetch(ticker: str):
            try:
                return ticker, self.provider.history(ticker, periods[ticker]), None
            except MarketDataError as exc:
                return ticker, None, str(exc)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(fetch, tickers))
        refreshed, failed, added = [], [], 0
        for ticker, frame, error in results:     # the session is used on this thread only
            if error:
                failed.append({"ticker": ticker, "error": error})
            else:
                added += self.save(ticker, frame)
                refreshed.append(ticker)
        return {"refreshed": refreshed, "newDays": added, "failed": failed}

    # ------------------------------------------------------------ pass-through
    def quote(self, ticker: str) -> dict:
        return self.provider.quote(ticker)

    def earnings_surprises(self, ticker: str) -> pd.Series:
        return self.provider.earnings_surprises(ticker)

    def profile(self, ticker: str) -> dict:
        return self.provider.profile(ticker)

    def actions(self, ticker: str) -> pd.DataFrame:
        return self.provider.actions(ticker)

    def calendar(self, ticker: str) -> dict:
        return self.provider.calendar(ticker)

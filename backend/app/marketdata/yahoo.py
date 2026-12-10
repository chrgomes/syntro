"""
Yahoo Finance provider, via the `yfinance` library (no API key).

yfinance is an unofficial, community-maintained library. It's fine for a personal research
tool, but Yahoo can change or throttle it, so keep it updated (pip install -U yfinance) and
don't rely on it for production trading. Prices saved by MarketDataService keep the app
usable when Yahoo is down.
"""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .base import MarketDataError, TTLCache, normalize_index, validate_ticker

PRICE_TTL = 15 * 60            # daily history: 15 minutes
QUOTE_TTL = 30                 # live quote: 30 seconds
EARNINGS_TTL = 12 * 60 * 60


def _yf():
    try:
        import yfinance as yf
    except ImportError as exc:  # pragma: no cover
        raise MarketDataError("yfinance is not installed. Run: pip install yfinance") from exc
    return yf


class YahooProvider:
    name = "yahoo"
    label = "Yahoo Finance"

    def __init__(self) -> None:
        self.cache = TTLCache()

    def history(self, ticker: str, period: str) -> pd.DataFrame:
        ticker = validate_ticker(ticker)

        def fetch():
            try:
                raw = _yf().Ticker(ticker).history(period=period, interval="1d", auto_adjust=True)
            except Exception as exc:
                raise MarketDataError(f"Yahoo Finance request for {ticker} failed: {exc}") from exc
            if raw is None or raw.empty or "Close" not in raw:
                raise MarketDataError(
                    f"No price data found for {ticker}. Check the symbol "
                    "(Canadian stocks need a suffix, e.g. SHOP.TO)."
                )
            cols = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in raw]
            return normalize_index(raw[cols]).dropna(subset=["Close"])

        return self.cache.get(("history", ticker, period), PRICE_TTL, fetch)

    def quote(self, ticker: str) -> dict:
        """Latest price with change vs previous close (delayed for some exchanges)."""
        ticker = validate_ticker(ticker)

        def fetch():
            t = _yf().Ticker(ticker)
            price = prev = None
            currency = None
            try:
                fi = t.fast_info
                price = fi.get("lastPrice") or fi.get("last_price")
                prev = fi.get("previousClose") or fi.get("previous_close")
                currency = fi.get("currency")
            except Exception:
                pass
            if price is None:
                try:
                    intraday = t.history(period="2d", interval="1m")
                    if not intraday.empty:
                        price = float(intraday["Close"].iloc[-1])
                except Exception:
                    pass
            if price is None:
                raise MarketDataError(f"No live quote available for {ticker}.")
            price = float(price)
            prev = float(prev) if prev else None
            return {
                "ticker": ticker,
                "price": price,
                "previousClose": prev,
                "change": price - prev if prev else None,
                "changePct": (price / prev - 1) if prev else None,
                "currency": currency,
                "asOf": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }

        return self.cache.get(("quote", ticker), QUOTE_TTL, fetch)

    def earnings_surprises(self, ticker: str) -> pd.Series:
        """
        EPS surprise as a fraction (0.05 = +5%), indexed by the trading day the market could
        first react: after-close reports count for the next day. Empty for ETFs and on errors.
        """
        ticker = validate_ticker(ticker)

        def fetch():
            try:
                df = _yf().Ticker(ticker).get_earnings_dates(limit=40)
            except Exception:
                return pd.Series(dtype=float)
            if df is None or df.empty:
                return pd.Series(dtype=float)

            col = next((c for c in df.columns if c.replace(" ", "").lower() == "surprise(%)"), None)
            if col is None and {"Reported EPS", "EPS Estimate"} <= set(df.columns):
                est = df["EPS Estimate"].replace(0, np.nan)
                surprise = (df["Reported EPS"] - est) / est.abs()
            elif col is not None:
                surprise = pd.to_numeric(df[col], errors="coerce") / 100
            else:
                return pd.Series(dtype=float)

            stamps = pd.to_datetime(surprise.index)
            if stamps.tz is not None:
                stamps = stamps.tz_convert("America/New_York").tz_localize(None)
            react = [
                (s.normalize() + pd.offsets.BDay(1)) if s.hour >= 16 else s.normalize()
                for s in stamps
            ]
            out = pd.Series(surprise.values, index=pd.DatetimeIndex(react)).dropna()
            out = out.clip(-2, 2)  # tame extreme values from tiny estimates
            return out[~out.index.duplicated(keep="last")].sort_index()

        return self.cache.get(("earnings", ticker), EARNINGS_TTL, fetch)

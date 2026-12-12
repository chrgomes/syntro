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

from .base import ACTION_COLUMNS, MarketDataError, TTLCache, empty_actions, empty_calendar, normalize_index, validate_ticker

PRICE_TTL = 15 * 60            # daily history: 15 minutes
QUOTE_TTL = 30                 # live quote: 30 seconds
EARNINGS_TTL = 12 * 60 * 60
PROFILE_TTL = 6 * 60 * 60
ACTIONS_TTL = 12 * 60 * 60
CALENDAR_TTL = 6 * 60 * 60
SUMMARY_CHARS = 900


def _clean_num(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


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

    def profile(self, ticker: str) -> dict:
        """Company or fund details from Yahoo's quote summary (slow, so cached for hours)."""
        ticker = validate_ticker(ticker)

        def fetch():
            try:
                info = _yf().Ticker(ticker).info or {}
            except Exception as exc:
                raise MarketDataError(f"Yahoo Finance has no profile for {ticker} right now ({exc}).") from exc
            name = info.get("longName") or info.get("shortName")
            if not name:
                raise MarketDataError(f"Yahoo Finance didn't return company details for {ticker}. It may be busy: try again later.")
            summary = (info.get("longBusinessSummary") or "").strip()
            if len(summary) > SUMMARY_CHARS:
                summary = summary[:SUMMARY_CHARS].rsplit(" ", 1)[0] + "…"
            dy = _clean_num(info.get("trailingAnnualDividendYield"))      # a fraction, unlike dividendYield
            return {
                "ticker": ticker, "name": name, "type": (info.get("quoteType") or "").lower() or None,
                "sector": info.get("sector") or info.get("category"), "industry": info.get("industry"),
                "exchange": info.get("fullExchangeName") or info.get("exchange"), "country": info.get("country"),
                "currency": info.get("currency"), "website": info.get("website"), "summary": summary or None,
                "employees": _clean_num(info.get("fullTimeEmployees")),
                "marketCap": _clean_num(info.get("marketCap") or info.get("totalAssets")),
                "trailingPE": _clean_num(info.get("trailingPE")), "forwardPE": _clean_num(info.get("forwardPE")),
                "dividendYield": dy, "beta": _clean_num(info.get("beta") or info.get("beta3Year")),
                "averageVolume": _clean_num(info.get("averageVolume")),
            }

        return self.cache.get(("profile", ticker), PROFILE_TTL, fetch)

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

    def calendar(self, ticker: str) -> dict:
        ticker = validate_ticker(ticker)

        def day(v):
            if v is None:
                return None
            try:
                return pd.Timestamp(v).date()
            except (TypeError, ValueError):
                return None

        def fetch():
            try:
                raw = _yf().Ticker(ticker).calendar
            except Exception as exc:
                text = str(exc)
                if "404" in text or "No fundamentals" in text:      # funds have no calendar
                    return empty_calendar()
                raise MarketDataError(f"Yahoo Finance request for {ticker}'s calendar failed: {exc}") from exc
            if not isinstance(raw, dict) or not raw:
                return empty_calendar()
            earnings = raw.get("Earnings Date") or []
            if not isinstance(earnings, (list, tuple)):
                earnings = [earnings]
            return {
                "earnings": sorted(d for d in (day(e) for e in earnings) if d),
                "epsAverage": _clean_num(raw.get("Earnings Average")), "epsLow": _clean_num(raw.get("Earnings Low")),
                "epsHigh": _clean_num(raw.get("Earnings High")), "revenueAverage": _clean_num(raw.get("Revenue Average")),
                "exDividend": day(raw.get("Ex-Dividend Date")), "dividendDate": day(raw.get("Dividend Date")),
            }

        return self.cache.get(("calendar", ticker), CALENDAR_TTL, fetch)

    def actions(self, ticker: str) -> pd.DataFrame:
        ticker = validate_ticker(ticker)

        def fetch():
            try:
                raw = _yf().Ticker(ticker).get_actions(period="max")
            except Exception as exc:
                raise MarketDataError(f"Yahoo Finance request for {ticker}'s dividends and splits failed: {exc}") from exc
            if raw is None or raw.empty:
                return empty_actions()
            raw = raw.rename(columns={"Stock Splits": "Splits"})
            for c in ACTION_COLUMNS:
                if c not in raw:
                    raw[c] = 0.0
            out = normalize_index(raw[ACTION_COLUMNS].astype(float).fillna(0.0))
            return out[(out["Dividends"] > 0) | (out["Splits"] > 0)]

        return self.cache.get(("actions", ticker), ACTIONS_TTL, fetch)

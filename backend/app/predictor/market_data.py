"""
Live market data for the admin Predictor.

Sources:
  - Yahoo Finance via the `yfinance` library (no API key):
      daily prices and volume, market index, earnings surprises, latest quote.
      yfinance is an unofficial, community-maintained library. It's great for
      learning and personal projects, but Yahoo can change or throttle it, so
      keep it updated (pip install -U yfinance) and don't rely on it for
      production trading.
  - Alpha Vantage NEWS_SENTIMENT (optional, needs a free API key):
      daily news sentiment for the ticker. Set ALPHAVANTAGE_API_KEY in the
      environment to enable it. The free tier allows about 25 requests a day,
      so results are cached for 12 hours.

Everything is cached in memory to stay polite to the providers.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

TICKER_RE = re.compile(r"^[A-Za-z0-9.\-^=]{1,15}$")

PRICE_TTL = 15 * 60            # daily history: 15 minutes
QUOTE_TTL = 30                 # live quote: 30 seconds
EARNINGS_TTL = 12 * 60 * 60
SENTIMENT_TTL = 12 * 60 * 60

ALPHA_VANTAGE_URL = "https://www.alphavantage.co/query"


class MarketDataError(ValueError):
    """Raised for bad tickers or provider failures; shown to the user."""


# ---------------------------------------------------------------- cache
_cache: dict[tuple, tuple[float, object]] = {}
_lock = threading.Lock()


def _cached(key: tuple, ttl: int, fetch):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fetch()
    with _lock:
        _cache[key] = (now, value)
    return value


def validate_ticker(ticker: str) -> str:
    ticker = (ticker or "").strip().upper()
    if not TICKER_RE.match(ticker):
        raise MarketDataError(f"'{ticker}' doesn't look like a valid ticker symbol.")
    return ticker


def _yf():
    try:
        import yfinance as yf
    except ImportError as exc:  # pragma: no cover
        raise MarketDataError("yfinance is not installed. Run: pip install yfinance") from exc
    return yf


# ---------------------------------------------------------------- prices
def _normalize_index(df: pd.DataFrame) -> pd.DataFrame:
    idx = pd.to_datetime(df.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    df = df.copy()
    df.index = idx.normalize()
    df.index.name = "Date"
    return df[~df.index.duplicated(keep="last")].sort_index()


def fetch_history(ticker: str, period: str = "5y") -> pd.DataFrame:
    """Daily split- and dividend-adjusted Open/High/Low/Close and Volume."""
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
        return _normalize_index(raw[cols]).dropna(subset=["Close"])

    return _cached(("history", ticker, period), PRICE_TTL, fetch)


# ---------------------------------------------------------------- earnings
def fetch_earnings_surprises(ticker: str) -> pd.Series:
    """
    EPS surprise as a fraction (0.05 = +5%), indexed by the trading day the
    market could first react. After-hours reports count for the next day.
    Returns an empty series if the data isn't available (e.g. ETFs).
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
        # Reports at or after 4 pm (or before the open, still dated that day) ->
        # only after-close reports shift to the next business day.
        react = [
            (s.normalize() + pd.offsets.BDay(1)) if s.hour >= 16 else s.normalize()
            for s in stamps
        ]
        out = pd.Series(surprise.values, index=pd.DatetimeIndex(react)).dropna()
        out = out.clip(-2, 2)  # tame extreme values from tiny estimates
        return out[~out.index.duplicated(keep="last")].sort_index()

    return _cached(("earnings", ticker), EARNINGS_TTL, fetch)


# ---------------------------------------------------------------- sentiment
def alpha_vantage_key() -> str | None:
    key = os.environ.get("ALPHAVANTAGE_API_KEY", "").strip()
    return key or None


def fetch_news_sentiment(ticker: str) -> pd.Series:
    """
    Daily average Alpha Vantage sentiment score for this ticker (-1 to +1),
    from up to 1000 recent articles. Empty if no key or the call fails.
    Free-tier coverage reaches back weeks to months, not years, so older days
    are treated as neutral by the predictor.
    """
    key = alpha_vantage_key()
    if not key:
        return pd.Series(dtype=float)
    ticker = validate_ticker(ticker)

    def fetch():
        time_from = (datetime.now(timezone.utc) - timedelta(days=730)).strftime("%Y%m%dT0000")
        try:
            resp = requests.get(
                ALPHA_VANTAGE_URL,
                params={
                    "function": "NEWS_SENTIMENT",
                    "tickers": ticker,
                    "time_from": time_from,
                    "limit": 1000,
                    "sort": "LATEST",
                    "apikey": key,
                },
                timeout=20,
            )
            data = resp.json()
        except Exception:
            return pd.Series(dtype=float)

        rows = []
        for item in data.get("feed", []):
            for ts in item.get("ticker_sentiment", []):
                if ts.get("ticker", "").upper() != ticker:
                    continue
                try:
                    score = float(ts["ticker_sentiment_score"])
                    relevance = float(ts.get("relevance_score", 1))
                    published = datetime.strptime(item["time_published"][:15], "%Y%m%dT%H%M%S")
                except (KeyError, ValueError):
                    continue
                # News after the 4 pm close counts toward the next trading day
                day = pd.Timestamp(published.date())
                if published.hour >= 16:
                    day += pd.offsets.BDay(1)
                rows.append((day, score, relevance))

        if not rows:
            return pd.Series(dtype=float)
        df = pd.DataFrame(rows, columns=["day", "score", "w"])
        df["ws"] = df["score"] * df["w"]
        daily = df.groupby("day")["ws"].sum() / df.groupby("day")["w"].sum().replace(0, np.nan)
        return daily.clip(-1, 1).dropna().sort_index()

    return _cached(("sentiment", ticker), SENTIMENT_TTL, fetch)


# ---------------------------------------------------------------- assemble
def load_live_data(ticker: str, market: str | None, period: str = "5y"):
    """
    Returns (stock_df, market_df_or_None, sources) ready for run_prediction().
    stock_df has Close, Volume, and when available EarningsSurprise and Sentiment.
    """
    ticker = validate_ticker(ticker)
    sources = [f"Yahoo Finance daily prices for {ticker}"]

    stock = fetch_history(ticker, period)

    market_df = None
    if market:
        market = validate_ticker(market)
        if market == ticker:
            raise MarketDataError("Pick a market index different from the stock itself.")
        market_df = fetch_history(market, period)[["Close"]]
        sources.append(f"Yahoo Finance daily prices for {market} (market)")

    surprises = fetch_earnings_surprises(ticker)
    if not surprises.empty:
        stock = stock.copy()
        # Map each surprise onto the first trading day on/after its reaction date
        positions = stock.index.searchsorted(surprises.index)
        es = pd.Series(np.nan, index=stock.index)
        for pos, value in zip(positions, surprises.values):
            if 0 <= pos < len(es):
                es.iloc[pos] = value
        if es.notna().any():
            stock["EarningsSurprise"] = es
            sources.append(f"Yahoo Finance earnings surprises ({int(es.notna().sum())} reports)")

    sentiment = fetch_news_sentiment(ticker)
    if not sentiment.empty:
        stock = stock.copy()
        s = sentiment.reindex(stock.index)
        if s.notna().sum() >= 20:
            stock["Sentiment"] = s.fillna(0.0)   # no news = neutral
            sources.append(f"Alpha Vantage news sentiment ({int(s.notna().sum())} days with news)")

    return stock, market_df, sources


def fetch_quote(ticker: str) -> dict:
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

    return _cached(("quote", ticker), QUOTE_TTL, fetch)

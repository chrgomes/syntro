"""
Builds the Predictor's input from market data.

Prices, volume and earnings surprises come through the market data adapter
(app.marketdata, Yahoo Finance by default), which saves every daily bar. News sentiment
is an optional extra from Alpha Vantage NEWS_SENTIMENT: set ALPHAVANTAGE_API_KEY to
enable it. The free tier allows about 25 requests a day, so results are cached 12 hours.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from ..marketdata import MarketDataError, MarketDataService, validate_ticker
from ..marketdata.base import TTLCache

__all__ = ["MarketDataError", "alpha_vantage_key", "fetch_news_sentiment", "load_live_data"]

SENTIMENT_TTL = 12 * 60 * 60
ALPHA_VANTAGE_URL = "https://www.alphavantage.co/query"
_cache = TTLCache()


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

    return _cache.get(("sentiment", ticker), SENTIMENT_TTL, fetch)


# ---------------------------------------------------------------- assemble
def load_live_data(md: MarketDataService, ticker: str, market: str | None, period: str = "5y", *,
                   sentiment: bool = True):
    """
    Returns (stock_df, market_df_or_None, sources) ready for a predictor.
    stock_df has Close, Volume, and when available EarningsSurprise and Sentiment.
    """
    ticker = validate_ticker(ticker)
    history = md.history(ticker, period)
    stock = history.frame
    sources = [history.source]

    market_df = None
    if market:
        market = validate_ticker(market)
        if market == ticker:
            raise MarketDataError("Pick a market index different from the stock itself.")
        market_history = md.history(market, period)
        market_df = market_history.frame[["Close"]]
        sources.append(f"{market_history.source} (market)")

    surprises = md.earnings_surprises(ticker)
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
            sources.append(f"{md.provider.label} earnings surprises ({int(es.notna().sum())} reports)")

    news = fetch_news_sentiment(ticker) if sentiment else pd.Series(dtype=float)
    if not news.empty:
        stock = stock.copy()
        s = news.reindex(stock.index)
        if s.notna().sum() >= 20:
            stock["Sentiment"] = s.fillna(0.0)   # no news = neutral
            sources.append(f"Alpha Vantage news sentiment ({int(s.notna().sum())} days with news)")

    return stock, market_df, sources

"""
Market data adapter: one interface over whichever provider supplies prices.

  base.py      MarketDataProvider interface, MarketDataError, ticker validation, TTL cache
  yahoo.py     Yahoo Finance via yfinance (the default; no API key)
  fake.py      repeatable synthetic prices for tests and offline work
  service.py   MarketDataService: reads through the provider, saves every daily bar to
               price_bars, and falls back to saved bars when the provider fails

Pick the provider with MARKET_DATA_PROVIDER (yahoo | fake). Code reads market data with
`market_data(db)`; tests swap the provider with `set_provider(...)`.
"""
from __future__ import annotations

import threading

from sqlalchemy.orm import Session

from .base import PERIODS, MarketDataError, MarketDataProvider, validate_ticker
from .fake import FakeProvider
from .service import History, MarketDataService
from .yahoo import YahooProvider

__all__ = [
    "PERIODS", "FakeProvider", "History", "MarketDataError", "MarketDataProvider", "MarketDataService",
    "YahooProvider", "get_provider", "market_data", "set_provider", "validate_ticker",
]

PROVIDERS = {"yahoo": YahooProvider, "fake": FakeProvider}
_provider: MarketDataProvider | None = None
_lock = threading.Lock()


def get_provider() -> MarketDataProvider:
    global _provider
    with _lock:
        if _provider is None:
            from ..config import settings

            name = settings.market_data_provider
            if name not in PROVIDERS:
                raise RuntimeError(f"MARKET_DATA_PROVIDER must be one of {', '.join(PROVIDERS)}, not {name!r}")
            _provider = PROVIDERS[name]()
        return _provider


def set_provider(provider: MarketDataProvider | None) -> None:
    """Replace the provider (tests); None goes back to the configured one."""
    global _provider
    with _lock:
        _provider = provider


def market_data(db: Session) -> MarketDataService:
    return MarketDataService(db, get_provider())

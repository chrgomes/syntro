"""Market data adapter: saving bars, overwriting adjusted prices, and falling back when the provider is down."""
import pandas as pd
import pytest

from .test_api import fresh_db  # noqa: F401,I001  (sets the test environment; pytest fixture)

from app.db import SessionLocal  # noqa: E402
from app.marketdata import FakeProvider, MarketDataError, MarketDataService  # noqa: E402
from app.models import PriceBar  # noqa: E402


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


def _count(db, ticker):
    return db.query(PriceBar).filter_by(ticker=ticker).count()


def test_history_saves_bars_once(db):
    md = MarketDataService(db, FakeProvider(end="2026-06-30"))
    h = md.history("aapl", "3mo")
    assert not h.stale and "Synthetic test data daily prices for AAPL" == h.source
    assert _count(db, "AAPL") == len(h.frame) == 63

    md.history("AAPL", "3mo")                     # same days again: no duplicates
    assert _count(db, "AAPL") == 63
    md.history("AAPL", "6mo")                     # longer period: only the older days are added
    assert _count(db, "AAPL") == 126


def test_changed_prices_overwrite_saved_days(db):
    day = pd.Timestamp("2026-06-30")
    provider = FakeProvider({"XYZ": pd.DataFrame({"Close": [10.0]}, index=[day])})
    md = MarketDataService(db, provider)
    md.history("XYZ", "1mo")
    provider.frames["XYZ"] = pd.DataFrame({"Close": [9.5], "Volume": [100.0]}, index=[day])  # adjusted after a dividend
    md.history("XYZ", "1mo")
    bar = db.query(PriceBar).filter_by(ticker="XYZ").one()
    assert (bar.close, bar.volume) == (9.5, 100.0)


def test_falls_back_to_saved_bars_when_provider_is_down(db):
    provider = FakeProvider()
    md = MarketDataService(db, provider)
    fresh = md.history("MSFT", "1y")
    provider.down = True
    stale = md.history("MSFT", "1y")
    assert stale.stale and "unavailable" in stale.source
    assert stale.frame["Close"].round(6).tolist() == fresh.frame["Close"].round(6).tolist()

    with pytest.raises(MarketDataError):           # nothing saved for this one
        md.history("NVDA", "1y")
    with pytest.raises(MarketDataError):           # caller asked for fresh data only
        md.history("MSFT", "1y", fallback=False)


def test_bad_ticker(db):
    md = MarketDataService(db, FakeProvider())
    with pytest.raises(MarketDataError):
        md.history("not a ticker!", "1y")
    with pytest.raises(MarketDataError):
        md.history("BADX", "1y")
    assert _count(db, "BADX") == 0

"""
The market overview's universe: market indexes, sector funds and large companies in the US and
Canada. Fixed so movers and sector moves always compare like with like; stocks on the watchlist
are added to it when the overview is built.

Sectors follow GICS. The US sector funds are the Select Sector SPDRs; the Canadian ones are the
iShares S&P/TSX Capped sector funds, which exist for seven of the eleven sectors.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sector:
    key: str
    label: str
    us: str              # US sector fund
    ca: str | None       # Canadian sector fund, where one exists


@dataclass(frozen=True)
class Member:
    ticker: str
    name: str
    region: str          # US | CA
    kind: str            # index | sector | stock
    sector: str | None = None


SECTORS: tuple[Sector, ...] = (
    Sector("tech", "Technology", "XLK", "XIT.TO"),
    Sector("comm", "Communication", "XLC", None),
    Sector("discretionary", "Consumer discretionary", "XLY", None),
    Sector("staples", "Consumer staples", "XLP", "XST.TO"),
    Sector("energy", "Energy", "XLE", "XEG.TO"),
    Sector("financials", "Financials", "XLF", "XFN.TO"),
    Sector("health", "Health care", "XLV", None),
    Sector("industrials", "Industrials", "XLI", None),
    Sector("materials", "Materials", "XLB", "XMA.TO"),
    Sector("utilities", "Utilities", "XLU", "XUT.TO"),
    Sector("realestate", "Real estate", "XLRE", "XRE.TO"),
)
SECTOR_BY_KEY = {s.key: s for s in SECTORS}

INDEXES: tuple[Member, ...] = (
    Member("SPY", "S&P 500", "US", "index"),
    Member("QQQ", "Nasdaq 100", "US", "index"),
    Member("DIA", "Dow Jones", "US", "index"),
    Member("IWM", "Russell 2000", "US", "index"),
    Member("XIU.TO", "S&P/TSX 60", "CA", "index"),
)

_STOCKS = {
    "US": (
        ("AAPL", "Apple", "tech"), ("MSFT", "Microsoft", "tech"), ("NVDA", "Nvidia", "tech"),
        ("AVGO", "Broadcom", "tech"), ("ORCL", "Oracle", "tech"), ("AMD", "AMD", "tech"),
        ("GOOGL", "Alphabet", "comm"), ("META", "Meta Platforms", "comm"), ("NFLX", "Netflix", "comm"),
        ("AMZN", "Amazon", "discretionary"), ("TSLA", "Tesla", "discretionary"),
        ("HD", "Home Depot", "discretionary"), ("MCD", "McDonald's", "discretionary"),
        ("WMT", "Walmart", "staples"), ("COST", "Costco", "staples"), ("PG", "Procter & Gamble", "staples"),
        ("KO", "Coca-Cola", "staples"),
        ("XOM", "Exxon Mobil", "energy"), ("CVX", "Chevron", "energy"),
        ("JPM", "JPMorgan Chase", "financials"), ("BRK-B", "Berkshire Hathaway", "financials"),
        ("V", "Visa", "financials"), ("MA", "Mastercard", "financials"), ("BAC", "Bank of America", "financials"),
        ("LLY", "Eli Lilly", "health"), ("UNH", "UnitedHealth", "health"), ("JNJ", "Johnson & Johnson", "health"),
        ("MRK", "Merck", "health"),
        ("CAT", "Caterpillar", "industrials"), ("GE", "GE Aerospace", "industrials"),
        ("LIN", "Linde", "materials"), ("NEE", "NextEra Energy", "utilities"), ("PLD", "Prologis", "realestate"),
    ),
    "CA": (
        ("SHOP.TO", "Shopify", "tech"), ("CSU.TO", "Constellation Software", "tech"),
        ("BCE.TO", "BCE", "comm"), ("T.TO", "Telus", "comm"),
        ("DOL.TO", "Dollarama", "discretionary"),
        ("ATD.TO", "Alimentation Couche-Tard", "staples"), ("L.TO", "Loblaw", "staples"),
        ("ENB.TO", "Enbridge", "energy"), ("CNQ.TO", "Canadian Natural Resources", "energy"),
        ("SU.TO", "Suncor Energy", "energy"),
        ("RY.TO", "Royal Bank of Canada", "financials"), ("TD.TO", "TD Bank", "financials"),
        ("BMO.TO", "Bank of Montreal", "financials"), ("BNS.TO", "Scotiabank", "financials"),
        ("BN.TO", "Brookfield", "financials"), ("MFC.TO", "Manulife", "financials"),
        ("CNR.TO", "CN Rail", "industrials"), ("CP.TO", "CPKC", "industrials"),
        ("NTR.TO", "Nutrien", "materials"), ("ABX.TO", "Barrick Mining", "materials"),
        ("AEM.TO", "Agnico Eagle", "materials"),
        ("FTS.TO", "Fortis", "utilities"),
    ),
}

STOCKS: tuple[Member, ...] = tuple(
    Member(t, name, region, "stock", sector) for region, rows in _STOCKS.items() for t, name, sector in rows
)
SECTOR_FUNDS: tuple[Member, ...] = tuple(
    Member(t, f"{s.label} sector", region, "sector", s.key)
    for s in SECTORS for region, t in (("US", s.us), ("CA", s.ca)) if t
)
MEMBERS: tuple[Member, ...] = INDEXES + SECTOR_FUNDS + STOCKS
BY_TICKER = {m.ticker: m for m in MEMBERS}


def region_of(ticker: str) -> str:
    """CA for Canadian listings (Toronto, Venture, NEO, CSE), otherwise US."""
    return "CA" if ticker.upper().endswith((".TO", ".V", ".NE", ".CN")) else "US"

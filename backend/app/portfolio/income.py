"""
Dividend income: what the ledger received by month, and what the holdings should pay over the next
twelve months. No database or network access here.

Expected payments come from each stock's dividends in the market data (per share, adjusted for
splits, by ex-date): the number paid in the last year sets the frequency (monthly, quarterly,
twice a year or yearly), and the latest regular payment is assumed to continue on the same
schedule. A payment more than twice the year's median is taken as a special dividend and left
out. Dates are ex-dates; the payment usually follows two to four weeks later.

Withholding: US-listed stocks' dividends lose an estimated 15% to US tax, except in retirement
accounts the tax treaty exempts (RRSP, RRIF, LIRA). In a taxable account it can be claimed as a
foreign tax credit. Canadian-listed funds holding US stocks have it taken inside the fund instead.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta

import pandas as pd

FREQUENCIES = (12, 4, 2, 1)
FREQUENCY_LABEL = {12: "Monthly", 4: "Quarterly", 2: "Twice a year", 1: "Yearly"}
SPECIAL = 2.0          # a payment this many times the median is a special dividend
STALE = 1.5            # no payment for this many intervals: assume it stopped
MONTHS_BACK = 24


def month(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def months(start: date, count: int) -> list[str]:
    y, m = start.year, start.month
    out = []
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def schedule(divs: pd.Series, today: date) -> dict | None:
    """
    A stock's dividend schedule from its history (ex-date -> amount per share): frequency per year,
    the regular amount, the last ex-date and the next expected ones in the coming year. None when
    it pays nothing regular.
    """
    if divs is None or divs.empty:
        return None
    divs = divs[divs > 0].sort_index()
    year = divs[divs.index > pd.Timestamp(today - timedelta(days=365))]
    if year.empty:
        return None
    median = float(year.median())
    regular = year[year <= SPECIAL * median] if len(year) > 1 else year
    n = min(FREQUENCIES, key=lambda f: abs(f - len(regular)))
    interval = timedelta(days=round(365 / n))
    last_day = regular.index[-1].date()
    if (today - last_day) > interval * STALE:
        return None
    amount = float(regular.iloc[-1])
    upcoming, d = [], last_day + interval
    while d <= today + timedelta(days=365):
        if d > today:
            upcoming.append(d)
        d += interval
    return {"frequency": n, "label": FREQUENCY_LABEL[n], "amount": amount, "annual": amount * n,
            "lastExDate": last_day.isoformat(), "nextExDate": upcoming[0].isoformat() if upcoming else None,
            "upcoming": upcoming, "specials": int(len(year) - len(regular))}


def withholding(listing_currency: str, rate: float) -> float:
    """Share of a dividend withheld: `rate` (the account type's) on US listings, none on Canadian."""
    return rate if listing_currency == "USD" else 0.0


ToBase = Callable[[str, date], float]       # (currency, day) -> base units per unit


def received(dividends: list[tuple[date, str, float, str | None]], to_base: ToBase, today: date,
             back: int = MONTHS_BACK) -> dict[str, float]:
    """Dividends the ledger recorded, by month, in the base currency, for the last `back` months.
    Each: (day, currency, amount, ticker)."""
    first = date(today.year, today.month, 1)
    for _ in range(back - 1):
        first = (first - timedelta(days=1)).replace(day=1)
    out = {m: 0.0 for m in months(first, back)}
    for day, currency, amount, _ in dividends:
        if day >= first and day <= today:
            out[month(day)] += amount * to_base(currency, day)
    return out


def forecast(holdings: list[dict], schedules: dict[str, dict | None], today: date) -> dict:
    """
    Expected income over the next twelve months. `holdings`: ticker, currency, quantity, fx (base
    per unit today), costBase, marketValueBase, withholding (the rate for this account). Returns
    per-holding rows and expected payments by month (gross and after withholding).
    """
    by_month: dict[str, dict[str, float]] = defaultdict(lambda: {"gross": 0.0, "net": 0.0})
    rows, payments = [], []
    for h in holdings:
        s = schedules.get(h["ticker"])
        wh = withholding(h["currency"], h.get("withholding", 0.0))
        if not s:
            rows.append({"ticker": h["ticker"], "currency": h["currency"], "quantity": h["quantity"], "pays": False,
                         "frequency": None, "label": None, "perShare": None, "annualPerShare": None, "annual": 0.0,
                         "annualNet": 0.0, "withholding": wh, "nextExDate": None, "lastExDate": None,
                         "yieldOnCost": None, "currentYield": None, "portfolio": h.get("portfolio")})
            continue
        each = h["quantity"] * s["amount"] * h["fx"]
        for d in s["upcoming"]:
            by_month[month(d)]["gross"] += each
            by_month[month(d)]["net"] += each * (1 - wh)
            payments.append({"day": d.isoformat(), "ticker": h["ticker"], "amount": each, "net": each * (1 - wh),
                             "perShare": s["amount"], "currency": h["currency"], "portfolio": h.get("portfolio")})
        annual = h["quantity"] * s["annual"] * h["fx"]
        rows.append({"ticker": h["ticker"], "currency": h["currency"], "quantity": h["quantity"], "pays": True,
                     "frequency": s["frequency"], "label": s["label"], "perShare": s["amount"],
                     "annualPerShare": s["annual"], "annual": annual, "annualNet": annual * (1 - wh),
                     "withholding": wh, "nextExDate": s["nextExDate"], "lastExDate": s["lastExDate"],
                     "specials": s["specials"],
                     "yieldOnCost": annual / h["costBase"] if h.get("costBase") else None,
                     "currentYield": annual / h["marketValueBase"] if h.get("marketValueBase") else None,
                     "portfolio": h.get("portfolio")})
    start = date(today.year, today.month, 1)
    ahead = months(start, 13)
    annual = sum(r["annual"] for r in rows)
    cost = sum(h.get("costBase") or 0.0 for h in holdings)
    value = sum(h.get("marketValueBase") or 0.0 for h in holdings)
    return {
        "rows": sorted(rows, key=lambda r: -r["annual"]),
        "months": [{"month": m, **by_month.get(m, {"gross": 0.0, "net": 0.0})} for m in ahead],
        "payments": sorted(payments, key=lambda p: p["day"]),
        "annual": annual, "annualNet": sum(r["annualNet"] for r in rows),
        "monthly": annual / 12,
        "yieldOnCost": annual / cost if cost > 0 else None,
        "currentYield": annual / value if value > 0 else None,
    }

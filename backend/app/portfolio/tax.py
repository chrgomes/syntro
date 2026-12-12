"""
Canadian capital gains for a calendar year, from the tracked portfolios' ledgers. No database or
network access here.

Adjusted cost base (ACB): identical shares held in all of a person's non-registered accounts form
one pool, so the ACB is averaged across every portfolio marked taxable, in Canadian dollars. A buy
adds its cost plus commission, converted at that day's rate; a sale takes out the average ACB of
the shares sold. Gain = proceeds - selling costs - ACB.

Superficial losses: a loss is denied, in proportion, when the same stock is bought in the 30 days
before or after the sale (in any account, registered ones included) and still held 30 days after
it. Shares: min(sold, bought in the window, held at the end) / sold. A denied loss is added to the
ACB of the shares bought back when they're in a taxable account; bought back in a registered
account, it's lost.

Splits: a split entry multiplies that account's shares and leaves the ACB alone, so the ACB per
share falls in proportion.

Not covered: currency gains on US cash, options, return of capital, mergers not entered as trades, and anything outside these ledgers. Rates are Yahoo's daily USD/CAD closes, not
the Bank of Canada's. A starting point for a tax return, checked against the broker's slips.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from .engine import Tx, listing_currency, shares

INCLUSION_RATE = 0.5         # share of a net capital gain that's taxable (the 2024 increase was cancelled in 2025)
WINDOW = timedelta(days=30)
EPS = 1e-9

ToCad = Callable[[str, date], float]       # (currency, day) -> CAD per unit


@dataclass(frozen=True)
class Entry:
    tx: Tx
    portfolio_id: int
    portfolio: str
    taxable: bool


def _order(entries: list[Entry]) -> list[Entry]:
    return sorted(entries, key=lambda e: (e.tx.day, e.tx.kind != "split", e.tx.id if e.tx.id is not None else 0))


def _held(entries: list[Entry], ticker: str, day: date) -> float:
    """Shares of `ticker` held across all accounts at the end of `day`, splits applied."""
    by_account: dict[int, list[Tx]] = defaultdict(list)
    for e in entries:
        if e.tx.ticker == ticker:
            by_account[e.portfolio_id].append(e.tx)
    return sum(shares(txs, through=day).get(ticker, 0.0) for txs in by_account.values())


def superficial(entries: list[Entry], sale: Entry) -> tuple[float, float]:
    """(share of the loss denied, share of the bought-back shares that are in taxable accounts)."""
    t = sale.tx
    lo, hi = t.day - WINDOW, t.day + WINDOW
    bought = [e for e in entries if e.tx.ticker == t.ticker and e.tx.kind == "buy" and lo <= e.tx.day <= hi
              and e is not sale]
    total = sum(e.tx.quantity for e in bought)
    if total <= EPS:
        return 0.0, 0.0
    substituted = min(t.quantity, total, _held(entries, t.ticker, hi))
    if substituted <= EPS:
        return 0.0, 0.0
    taxable_share = sum(e.tx.quantity for e in bought if e.taxable) / total
    return substituted / t.quantity, taxable_share


def report(entries: list[Entry], year: int, to_cad: ToCad) -> dict:
    """Dispositions and dividends in `year` for the taxable accounts, with the pooled ACB in CAD.
    `entries` holds every tracked portfolio's entries (registered ones too, for superficial losses)."""
    entries = _order(entries)
    qty: dict[tuple[str, int], float] = defaultdict(float)    # (ticker, portfolio) -> shares
    pool_acb: dict[str, float] = defaultdict(float)
    pending: dict[str, float] = defaultdict(float)     # denied losses waiting for the shares bought back
    sales, dividends = [], defaultdict(lambda: {"amount": 0.0, "amountCad": 0.0, "payments": 0})
    years: set[int] = set()
    year_end: list[dict] | None = None

    def pooled(ticker: str) -> float:
        return sum(q for (tk, _), q in qty.items() if tk == ticker)

    def snapshot() -> list[dict]:
        out = []
        for tk in sorted({tk for tk, _ in qty}):
            q = pooled(tk)
            if q > EPS:
                out.append({"ticker": tk, "quantity": q, "acb": pool_acb[tk], "acbPerShare": pool_acb[tk] / q})
        return out

    for e in entries:
        t = e.tx
        if year_end is None and t.day.year > year:
            year_end = snapshot()
        if not e.taxable:
            continue
        rate = to_cad(t.currency, t.day)
        mine = (t.ticker, e.portfolio_id)
        if t.kind == "split":
            qty[mine] *= t.quantity
        elif t.kind == "buy":
            qty[mine] += t.quantity
            pool_acb[t.ticker] += (t.quantity * t.price + t.fee) * rate
            if pending[t.ticker]:
                pool_acb[t.ticker] += pending.pop(t.ticker)
        elif t.kind == "sell":
            held = pooled(t.ticker)
            share = min(t.quantity / held, 1.0) if held > EPS else 1.0
            acb = pool_acb[t.ticker] * share
            proceeds, outlays = t.quantity * t.price * rate, t.fee * rate
            gain = proceeds - outlays - acb
            qty[mine] = max(qty[mine] - t.quantity, 0.0)
            pool_acb[t.ticker] -= acb
            if pooled(t.ticker) <= EPS:
                pool_acb[t.ticker] = 0.0
            denied = kept = 0.0
            if gain < -0.005:
                share_denied, taxable_share = superficial(entries, e)
                denied = -gain * share_denied
                kept = denied * taxable_share
                if kept:
                    if pooled(t.ticker) > EPS:
                        pool_acb[t.ticker] += kept
                    else:
                        pending[t.ticker] += kept
            years.add(t.day.year)
            if t.day.year == year:
                sales.append({
                    "day": t.day.isoformat(), "ticker": t.ticker, "quantity": t.quantity, "currency": t.currency,
                    "price": t.price, "rate": rate, "proceeds": proceeds, "outlays": outlays, "acb": acb,
                    "gain": gain, "denied": denied, "deniedAddedToCost": kept,
                    "reported": gain + denied, "portfolio": e.portfolio, "portfolioId": e.portfolio_id,
                })
        elif t.kind == "dividend":
            years.add(t.day.year)
            if t.day.year == year:
                key = (t.ticker or "", t.currency)
                d = dividends[key]
                d["amount"] += t.amount
                d["amountCad"] += t.amount * rate
                d["payments"] += 1

    gains = sum(s["reported"] for s in sales if s["reported"] > 0)
    losses = sum(s["reported"] for s in sales if s["reported"] < 0)
    net = gains + losses
    div_rows = []
    for (ticker, currency), d in sorted(dividends.items()):
        canadian = listing_currency(ticker) == "CAD" if ticker else currency == "CAD"
        div_rows.append({"ticker": ticker or None, "currency": currency, "canadian": canadian, **d})
    by_ticker: dict[str, dict] = {}
    for s in sales:
        b = by_ticker.setdefault(s["ticker"], {"ticker": s["ticker"], "sales": 0, "proceeds": 0.0, "acb": 0.0,
                                               "outlays": 0.0, "reported": 0.0})
        b["sales"] += 1
        for k in ("proceeds", "acb", "outlays", "reported"):
            b[k] += s[k]
    return {
        "year": year,
        "years": sorted(years | {year}, reverse=True),
        "inclusionRate": INCLUSION_RATE,
        "sales": sales,
        "byTicker": sorted(by_ticker.values(), key=lambda b: b["ticker"]),
        "totals": {
            "proceeds": sum(s["proceeds"] for s in sales), "acb": sum(s["acb"] for s in sales),
            "outlays": sum(s["outlays"] for s in sales), "gains": gains, "losses": losses, "net": net,
            "denied": sum(s["denied"] for s in sales),
            "taxable": net * INCLUSION_RATE if net > 0 else 0.0,
            "netLoss": -net if net < 0 else 0.0,
        },
        "dividends": div_rows,
        "dividendTotals": {
            "canadianCad": sum(d["amountCad"] for d in div_rows if d["canadian"]),
            "foreignCad": sum(d["amountCad"] for d in div_rows if not d["canadian"]),
        },
        "holdings": year_end if year_end is not None else snapshot(),     # at the end of the year
    }

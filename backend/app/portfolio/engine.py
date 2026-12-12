"""
Portfolio arithmetic, with no database or network access: replay a ledger, value it, and build
its daily history.

Currencies: each entry moves cash in its own currency (CAD or USD); a portfolio reports in its
base currency. Amounts are converted at the exchange rate of the entry's day, so the cost of a
US stock in a CAD portfolio is fixed in CAD when it's bought (as Canada's adjusted cost base is),
and its gain in CAD includes the currency's move since.

Cost: average cost. A buy adds its price times quantity plus the fee; a sell removes the average
cost of the shares sold, and the difference from its proceeds (less the fee) is realized gain.

Splits: a "split" entry multiplies the shares held by its ratio (in `quantity`: 4 for a 4-for-1
split, 0.1 for a 1-for-10 consolidation) and leaves the cost alone. It takes effect at the start of
its day, before that day's trades. Saved closes are adjusted for every split since, so the daily
history counts shares bought before a split as the shares they became.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

CURRENCIES = ("CAD", "USD")
KINDS = ("buy", "sell", "deposit", "withdraw", "dividend", "exchange", "split")
TRADES = ("buy", "sell")
MIN_SPLIT, MAX_SPLIT = 0.001, 1000.0      # split ratios accepted
CAD_SUFFIXES = (".TO", ".V", ".NE", ".CN")
FX_TICKER = "USDCAD=X"          # Canadian dollars per US dollar
EPS = 1e-9
CASH_EPS = 0.005                # half a cent


def other(currency: str) -> str:
    return "USD" if currency == "CAD" else "CAD"


def listing_currency(ticker: str) -> str:
    return "CAD" if ticker.upper().endswith(CAD_SUFFIXES) else "USD"


class LedgerError(ValueError):
    """An entry the ledger can't accept; the message is shown to the admin."""


@dataclass
class Tx:
    kind: str
    day: date
    currency: str
    ticker: str | None = None
    quantity: float | None = None
    price: float | None = None
    amount: float | None = None
    fee: float = 0.0
    id: int | None = None

    def moves(self) -> dict[str, float]:
        """This entry's effect on cash, by currency. An exchange pays `amount` in its currency and
        receives `quantity` in the other one."""
        if self.kind == "exchange":
            return {self.currency: -self.amount, other(self.currency): self.quantity}
        return {self.currency: self.cash()}

    def cash(self) -> float:
        """This entry's effect on cash in its own currency."""
        if self.kind == "exchange":
            return -self.amount
        if self.kind == "buy":
            return -(self.quantity * self.price + self.fee)
        if self.kind == "sell":
            return self.quantity * self.price - self.fee
        if self.kind == "withdraw":
            return -self.amount
        if self.kind == "split":
            return 0.0
        return self.amount                      # deposit, dividend


@dataclass
class Position:
    ticker: str
    currency: str
    quantity: float = 0.0
    cost_local: float = 0.0
    cost_base: float = 0.0


@dataclass
class Ledger:
    base: str
    positions: dict[str, Position] = field(default_factory=dict)
    cash: dict[str, float] = field(default_factory=lambda: {c: 0.0 for c in CURRENCIES})
    realized_base: float = 0.0
    dividends_base: float = 0.0
    fees_base: float = 0.0
    net_deposits_base: float = 0.0


FxFn = Callable[[str, str, date], float]   # (from currency, to currency, day) -> rate


def ordered(txs: list[Tx]) -> list[Tx]:
    """Ledger order: by day, splits first on their day, then by entry (new entries, without an id,
    last on their day)."""
    return sorted(txs, key=lambda t: (t.day, t.kind != "split", t.id if t.id is not None else float("inf")))


def shares(txs: list[Tx], *, before: date | None = None, through: date | None = None) -> dict[str, float]:
    """Shares of each stock held before the start of `before`, or at the end of `through` (all
    entries when neither is given), splits applied. Stocks no longer held are left out."""
    out: dict[str, float] = {}
    for t in ordered(txs):
        if (before is not None and t.day >= before) or (through is not None and t.day > through):
            break
        if t.kind in TRADES:
            out[t.ticker] = out.get(t.ticker, 0.0) + (t.quantity if t.kind == "buy" else -t.quantity)
        elif t.kind == "split" and t.ticker in out:
            out[t.ticker] *= t.quantity
    return {k: v for k, v in out.items() if v > EPS}


def later_splits(txs: list[Tx]) -> dict[int, float]:
    """For each trade (by its place in ledger order), the product of the ratios of its stock's
    splits that come after it: what one share then is now."""
    out: dict[int, float] = {}
    factor: dict[str, float] = {}
    ledger = ordered(txs)
    for i in range(len(ledger) - 1, -1, -1):
        t = ledger[i]
        if t.kind == "split":
            factor[t.ticker] = factor.get(t.ticker, 1.0) * t.quantity
        elif t.kind in TRADES:
            out[i] = factor.get(t.ticker, 1.0)
    return out


def replay(txs: list[Tx], base: str, fx: FxFn, *, paper: bool = False) -> Ledger:
    """
    Runs the ledger in order. Raises LedgerError for a sale of more shares than held at the time,
    or (paper portfolios) for cash going below zero.
    """
    led = Ledger(base=base)
    for t in ordered(txs):
        rate = fx(t.currency, base, t.day)
        if t.kind == "buy":
            p = led.positions.setdefault(t.ticker, Position(t.ticker, t.currency))
            cost = t.quantity * t.price + t.fee
            p.quantity += t.quantity
            p.cost_local += cost
            p.cost_base += cost * rate
        elif t.kind == "sell":
            p = led.positions.get(t.ticker)
            held = p.quantity if p else 0.0
            if t.quantity > held + EPS:
                raise LedgerError(f"Can't sell {t.quantity:g} {t.ticker} on {t.day:%b} {t.day.day}, {t.day.year}: "
                                  f"only {held:g} held then.")
            share = t.quantity / held
            cost_base, cost_local = p.cost_base * share, p.cost_local * share
            led.realized_base += (t.quantity * t.price - t.fee) * rate - cost_base
            p.quantity -= t.quantity
            p.cost_base -= cost_base
            p.cost_local -= cost_local
            if p.quantity <= EPS:
                del led.positions[t.ticker]
        elif t.kind in ("deposit", "withdraw"):
            led.net_deposits_base += (t.amount if t.kind == "deposit" else -t.amount) * rate
        elif t.kind == "dividend":
            led.dividends_base += t.amount * rate
        elif t.kind == "split":
            p = led.positions.get(t.ticker)
            if not p:
                raise LedgerError(f"No {t.ticker} held on {t.day:%b} {t.day.day}, {t.day.year} for the split to apply to.")
            p.quantity *= t.quantity
        if t.kind in TRADES:
            led.fees_base += t.fee * rate
        for c, delta in t.moves().items():
            led.cash[c] += delta
            if paper and led.cash[c] < -CASH_EPS:
                raise LedgerError(f"Not enough {c} cash on {t.day:%b} {t.day.day}, {t.day.year}: this would leave "
                                  f"{led.cash[c]:,.2f}.")
    return led


def value(led: Ledger, prices: dict[str, float], prev: dict[str, float], fx_now: Callable[[str], float],
          held_before: dict[str, float] | None = None) -> dict:
    """
    Current value from latest prices. The day's change uses the close before, on the shares held
    before the latest close's day (`held_before`; all shares when not given): shares bought since
    didn't make that move.
    """
    rows, invested, day_change = [], 0.0, 0.0
    for t, p in sorted(led.positions.items()):
        price = prices.get(t)
        rate = fx_now(p.currency)
        mv_local = p.quantity * price if price is not None else None
        mv_base = mv_local * rate if mv_local is not None else None
        if mv_base is not None:
            invested += mv_base
            if t in prev:
                qty = p.quantity if held_before is None else held_before.get(t, 0.0)
                day_change += qty * (price - prev[t]) * rate
        rows.append({
            "ticker": t, "currency": p.currency, "quantity": p.quantity,
            "averageCost": p.cost_local / p.quantity, "price": price,
            "marketValue": mv_local, "marketValueBase": mv_base, "costBase": p.cost_base,
            "unrealizedBase": mv_base - p.cost_base if mv_base is not None else None,
            "unrealizedPct": (mv_base / p.cost_base - 1) if mv_base is not None and p.cost_base > 0 else None,
        })
    cash_base = sum(amount * fx_now(c) for c, amount in led.cash.items())
    total = invested + cash_base
    for r in rows:
        r["weight"] = r["marketValueBase"] / total if r["marketValueBase"] is not None and total > 0 else None
    unrealized = sum(r["unrealizedBase"] for r in rows if r["unrealizedBase"] is not None)
    by_currency = {}
    for r in rows:
        if r["marketValueBase"] is not None:
            by_currency[r["currency"]] = by_currency.get(r["currency"], 0.0) + r["marketValueBase"]
    for c, amount in led.cash.items():
        if abs(amount) > CASH_EPS:
            by_currency[c] = by_currency.get(c, 0.0) + amount * fx_now(c)
    return {
        "holdings": rows,
        "cash": [{"currency": c, "amount": a, "amountBase": a * fx_now(c)} for c, a in led.cash.items()
                 if abs(a) > CASH_EPS or c == led.base],
        "summary": {
            "totalValue": total, "investedValue": invested, "cashValue": cash_base,
            "netDeposits": led.net_deposits_base, "gain": total - led.net_deposits_base,
            "gainPct": (total / led.net_deposits_base - 1) if led.net_deposits_base > 0 else None,
            "unrealized": unrealized, "realized": led.realized_base, "dividends": led.dividends_base,
            "fees": led.fees_base, "dayChange": day_change,
        },
        "byCurrency": [{"currency": c, "valueBase": v, "weight": v / total if total > 0 else None}
                       for c, v in sorted(by_currency.items())],
    }


def history(txs: list[Tx], base: str, closes: dict[str, pd.Series], fx_series: pd.Series | None,
            end: date) -> pd.DataFrame:
    """
    Daily value from the first entry to `end`, on weekdays: shares times each day's close (carried
    forward over gaps) plus cash, in the base currency, with net deposits alongside.
    Columns: value, invested, cash, netDeposits.
    """
    txs = ordered(txs)
    if not txs:
        return pd.DataFrame(columns=["value", "invested", "cash", "netDeposits"])
    days = pd.bdate_range(pd.Timestamp(txs[0].day), pd.Timestamp(end))
    if days.empty:
        days = pd.DatetimeIndex([pd.Timestamp(txs[0].day)])

    def on_days(deltas: dict[date, float]) -> pd.Series:
        """Running total of per-day changes, as of each day in `days` (weekend entries count from then)."""
        s = pd.Series(deltas, dtype=float)
        s.index = pd.DatetimeIndex(s.index)
        s = s.groupby(level=0).sum().cumsum()
        return s.reindex(s.index.union(days)).ffill().reindex(days).fillna(0.0)

    if fx_series is not None and not fx_series.empty:
        usdcad = fx_series.reindex(fx_series.index.union(days)).ffill().bfill().reindex(days)
    else:
        usdcad = pd.Series(1.0, index=days)

    def rate(currency: str) -> pd.Series:
        if currency == base:
            return pd.Series(1.0, index=days)
        return usdcad if currency == "USD" else 1 / usdcad      # USD -> CAD, or CAD -> USD

    invested = pd.Series(0.0, index=days)
    first_price: dict[str, float] = {}
    held: dict[str, dict[date, float]] = {}         # in today's shares: closes are split-adjusted
    factors = later_splits(txs)
    for i, t in enumerate(txs):
        if t.kind in TRADES:
            first_price.setdefault(t.ticker, t.price / factors[i])
            qty = (t.quantity if t.kind == "buy" else -t.quantity) * factors[i]
            held.setdefault(t.ticker, {})
            held[t.ticker][t.day] = held[t.ticker].get(t.day, 0.0) + qty
    for ticker, deltas in held.items():
        qty = on_days(deltas)
        close = closes.get(ticker)
        if close is None or close.empty:
            px = pd.Series(first_price[ticker], index=days)
        else:
            px = close.reindex(close.index.union(days)).ffill().reindex(days).fillna(first_price[ticker])
        invested += qty * px * rate(listing_currency(ticker))

    cash = pd.Series(0.0, index=days)
    for c in CURRENCIES:
        deltas: dict[date, float] = {}
        for t in txs:
            if c in t.moves():
                deltas[t.day] = deltas.get(t.day, 0.0) + t.moves()[c]
        if deltas:
            cash += on_days(deltas) * rate(c)

    flows: dict[date, float] = {}
    for t in txs:
        if t.kind in ("deposit", "withdraw"):
            amount = t.amount if t.kind == "deposit" else -t.amount
            r = rate(t.currency)
            at = r.asof(pd.Timestamp(t.day))
            flows[t.day] = flows.get(t.day, 0.0) + amount * float(r.iloc[0] if pd.isna(at) else at)
    net = on_days(flows) if flows else pd.Series(0.0, index=days)
    return pd.DataFrame({"value": invested + cash, "invested": invested, "cash": cash, "netDeposits": net})

"""
Dividends and stock splits to add to a portfolio, found in the market data. No database or network
access here: the caller passes the ledger, each stock's events and what was dismissed.

A split is suggested when the portfolio held the stock the day before it and the ledger has no
split for that stock within a week of it. A dividend is suggested when the portfolio held the stock
the day before its ex-date and the ledger has no dividend from that stock between five days before
the ex-date and 45 days after it (the payment usually follows the ex-date by a few weeks, and a
broker's statement shows that day).

Yahoo adjusts past dividends for later splits, as it does prices. The ledger keeps the shares that
were held at the time, so a dividend per share is multiplied back by the ratios of the splits after
it that the ledger records. While a split for a stock is waiting for a decision, that stock's
dividends wait too: the shares held depend on it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction

import pandas as pd

from .engine import Tx, listing_currency, ordered, shares

SPLIT_MATCH = timedelta(days=7)
DIVIDEND_BEFORE, DIVIDEND_AFTER = timedelta(days=5), timedelta(days=45)
US_WITHHOLDING = 15.0       # % withheld on US dividends paid to Canadian residents (treaty rate)


@dataclass(frozen=True)
class Dismissed:
    ticker: str
    kind: str
    day: date


def split_label(ratio: float) -> str:
    """4 -> "4-for-1", 0.1 -> "1-for-10", 1.5 -> "3-for-2"."""
    f = Fraction(ratio).limit_denominator(1000)
    return f"{f.numerator}-for-{f.denominator}"


def key(kind: str, ticker: str, day: date) -> str:
    return f"{kind}:{ticker}:{day.isoformat()}"


def suggest(txs: list[Tx], events: dict[str, pd.DataFrame], dismissed: set[Dismissed], today: date) -> dict:
    """
    {"items": suggestions, oldest first; "waiting": {ticker: dividends held back by a split
    awaiting a decision}}. Each suggestion has id, kind, ticker, day (ex-date), currency and
    `held` (shares the day before); a split adds ratio, label and after (shares after it); a
    dividend adds perShare (as paid then), gross and withholding (the suggested %).
    """
    txs = ordered(txs)
    items: list[dict] = []
    waiting: dict[str, int] = {}
    first_buy: dict[str, date] = {}
    for t in txs:
        if t.kind == "buy":
            first_buy.setdefault(t.ticker, t.day)
    for ticker, start in sorted(first_buy.items()):
        ev = events.get(ticker)
        if ev is None or ev.empty:
            continue
        ev = ev[(ev.index > pd.Timestamp(start)) & (ev.index <= pd.Timestamp(today))]
        recorded = [t for t in txs if t.ticker == ticker and t.kind == "split"]
        paid = [t.day for t in txs if t.ticker == ticker and t.kind == "dividend"]
        currency = listing_currency(ticker)
        pending = False
        for stamp, ratio in ev["Splits"][ev["Splits"] > 0].items():
            day = stamp.date()
            if any(abs(t.day - day) <= SPLIT_MATCH for t in recorded) or Dismissed(ticker, "split", day) in dismissed:
                continue
            held = shares(txs, before=day).get(ticker, 0.0)
            if held <= 0:
                continue
            pending = True
            items.append({"id": key("split", ticker, day), "kind": "split", "ticker": ticker, "day": day.isoformat(),
                          "currency": currency, "held": held, "ratio": float(ratio), "label": split_label(ratio),
                          "after": held * ratio})
        for stamp, per_share in ev["Dividends"][ev["Dividends"] > 0].items():
            day = stamp.date()
            if Dismissed(ticker, "dividend", day) in dismissed:
                continue
            if any(day - DIVIDEND_BEFORE <= d <= day + DIVIDEND_AFTER for d in paid):
                continue
            held = shares(txs, before=day).get(ticker, 0.0)
            if held <= 0:
                continue
            if pending:
                waiting[ticker] = waiting.get(ticker, 0) + 1
                continue
            factor = 1.0
            for t in recorded:
                if t.day > day:
                    factor *= t.quantity
            then = float(per_share) * factor
            items.append({"id": key("dividend", ticker, day), "kind": "dividend", "ticker": ticker,
                          "day": day.isoformat(), "currency": currency, "held": held, "perShare": then,
                          "gross": held * then, "withholding": US_WITHHOLDING if currency == "USD" else 0.0})
    items.sort(key=lambda s: (s["day"], s["kind"] != "split", s["ticker"]))
    return {"items": items, "waiting": waiting}


def entry(item: dict, *, day: date | None = None, withholding: float | None = None) -> dict:
    """The ledger entry for a suggestion: on `day` (the ex-date when not given), a dividend net of
    `withholding` % (the suggested rate when not given)."""
    ex = date.fromisoformat(item["day"])
    when = day or ex
    if item["kind"] == "split":
        return {"kind": "split", "day": when, "ticker": item["ticker"], "quantity": item["ratio"],
                "currency": item["currency"], "note": f"{item['label']} split (ex-date {ex.isoformat()})"}
    rate = item["withholding"] if withholding is None else withholding
    gross = item["gross"]
    withheld = round(gross * rate / 100, 2)
    net = round(gross, 2) - withheld
    note = f"Ex-date {ex.isoformat()}: {item['perShare']:.4g}/share on {item['held']:g} shares"
    if withheld:
        note += f", gross {gross:,.2f} less {rate:g}% withheld ({withheld:,.2f})"
    return {"kind": "dividend", "day": when, "ticker": item["ticker"], "amount": net, "currency": item["currency"],
            "note": note}


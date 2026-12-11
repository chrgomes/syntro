"""Portfolios: between the database, the market data service and the engine."""
from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..marketdata import MarketDataError, MarketDataService, validate_ticker
from ..models import Portfolio, PortfolioTransaction, PriceBar
from . import engine
from .engine import FX_TICKER, LedgerError, Tx, listing_currency


def to_tx(row: PortfolioTransaction) -> Tx:
    return Tx(kind=row.kind, day=row.day, currency=row.currency, ticker=row.ticker, quantity=row.quantity,
              price=row.price, amount=row.amount, fee=row.fee or 0.0, id=row.id)


def tickers_of(txs: list[Tx]) -> list[str]:
    return sorted({t.ticker for t in txs if t.ticker})


def needs_fx(portfolio: Portfolio, txs: list[Tx]) -> bool:
    return any(t.currency != portfolio.base_currency for t in txs) or any(
        listing_currency(t) != portfolio.base_currency for t in tickers_of(txs))


class Rates:
    """USD/CAD from saved daily closes: the rate on a day is that day's close, or the last one before."""

    def __init__(self, md: MarketDataService, required: bool) -> None:
        frame = md.stored(FX_TICKER)
        self.series = frame["Close"] if not frame.empty else pd.Series(dtype=float)
        if required and self.series.empty:
            raise LedgerError("No USD/CAD exchange rate is saved yet. Refresh prices to fetch it.")

    def usdcad(self, day: date | None = None) -> float:
        if self.series.empty:
            return 1.0
        if day is None:
            return float(self.series.iloc[-1])
        at = self.series.asof(pd.Timestamp(day))
        return float(self.series.iloc[0] if pd.isna(at) else at)

    def fx(self, frm: str, to: str, day: date | None = None) -> float:
        if frm == to:
            return 1.0
        r = self.usdcad(day)
        return r if frm == "USD" else 1 / r

    def now(self, base: str):
        return lambda currency: self.fx(currency, base)


def ensure_prices(md: MarketDataService, tickers: list[str]) -> list[dict]:
    """Fetches five years for any ticker without saved prices. Returns failures (ticker, error)."""
    saved = md.coverage(tickers)
    failed = []
    for t in tickers:
        if t not in saved:
            try:
                md.history(t, "5y")
            except MarketDataError as exc:
                failed.append({"ticker": t, "error": str(exc)})
    return failed


def latest_closes(db: Session, tickers: list[str]) -> tuple[dict[str, float], dict[str, float], date | None]:
    """Last saved close per ticker, the one before it, and the latest day among them."""
    last, prev, asof = {}, {}, None
    for t in tickers:
        rows = db.execute(select(PriceBar.day, PriceBar.close).where(PriceBar.ticker == t)
                          .order_by(PriceBar.day.desc()).limit(2)).all()
        if rows:
            last[t] = float(rows[0][1])
            asof = max(asof, rows[0][0]) if asof else rows[0][0]
            if len(rows) > 1:
                prev[t] = float(rows[1][1])
    return last, prev, asof


def held_before(txs: list[Tx], day: date | None) -> dict[str, float] | None:
    """Shares of each stock held before `day` (bought on or after it don't count in the day's change)."""
    if day is None:
        return None
    out: dict[str, float] = {}
    for t in txs:
        if t.kind in ("buy", "sell") and t.day < day:
            out[t.ticker] = out.get(t.ticker, 0.0) + (t.quantity if t.kind == "buy" else -t.quantity)
    return out


def summary(db: Session, md: MarketDataService, p: Portfolio) -> dict:
    """Headline numbers for the list page (errors are reported, not raised)."""
    txs = [to_tx(r) for r in p.transactions]
    base = {"id": p.id, "name": p.name, "baseCurrency": p.base_currency, "kind": p.kind, "note": p.note,
            "createdAt": p.created_at.isoformat() + "Z", "transactions": len(txs), "holdings": 0,
            "summary": None, "error": None}
    try:
        rates = Rates(md, needs_fx(p, txs))
        led = engine.replay(txs, p.base_currency, rates.fx, paper=p.kind == "paper")
        last, prev, asof = latest_closes(db, list(led.positions))
        val = engine.value(led, last, prev, rates.now(p.base_currency), held_before(txs, asof))
        base.update(holdings=len(led.positions), summary=val["summary"])
    except LedgerError as exc:
        base["error"] = str(exc)
    return base


def detail(db: Session, md: MarketDataService, p: Portfolio) -> dict:
    rows = list(p.transactions)
    txs = [to_tx(r) for r in rows]
    out = {"id": p.id, "name": p.name, "baseCurrency": p.base_currency, "kind": p.kind, "note": p.note,
           "createdAt": p.created_at.isoformat() + "Z", "error": None, "pricesAsOf": None, "fxRate": None,
           "holdings": [], "cash": [], "summary": None, "byCurrency": [], "history": [],
           "transactions": [_tx_out(r) for r in reversed(rows)]}
    try:
        rates = Rates(md, needs_fx(p, txs))
        led = engine.replay(txs, p.base_currency, rates.fx, paper=p.kind == "paper")
    except LedgerError as exc:
        out["error"] = str(exc)
        return out
    held = list(led.positions)
    last, prev, asof = latest_closes(db, held)
    val = engine.value(led, last, prev, rates.now(p.base_currency), held_before(txs, asof))
    tickers = tickers_of(txs)
    start = txs and min(t.day for t in txs)
    closes = {t: md.stored(t, start)["Close"] for t in tickers}
    ends = [c.index[-1].date() for c in closes.values() if not c.empty] + [t.day for t in txs]
    end = max(ends) if ends else date.today()
    hist = engine.history(txs, p.base_currency, closes, rates.series if not rates.series.empty else None, end)
    out.update(val)
    out["pricesAsOf"] = asof.isoformat() if asof else None
    out["fxRate"] = {"usdcad": rates.usdcad(), "asOf": rates.series.index[-1].date().isoformat()} \
        if not rates.series.empty else None
    out["history"] = [{"date": d.strftime("%Y-%m-%d"), "value": round(r.value, 2), "netDeposits": round(r.netDeposits, 2)}
                      for d, r in hist.iterrows()]
    return out


def _check_rate(md: MarketDataService, row: PortfolioTransaction) -> None:
    """Rejects an exchange whose rate is more than 10% off that day's USD/CAD close (a likely typo)."""
    ensure_prices(md, [FX_TICKER])
    rates = Rates(md, required=False)
    if rates.series.empty:
        return
    market = rates.fx(row.currency, engine.other(row.currency), row.day)
    given = row.quantity / row.amount
    if abs(given / market - 1) > 0.10:
        raise LedgerError(f"That rate ({given:.4f} {engine.other(row.currency)} per {row.currency}) is more than 10% "
                          f"from the day's market rate ({market:.4f}). Check the amounts.")


def exchange_for(md: MarketDataService, p: Portfolio, currency: str, needed: float, day: date) -> dict | None:
    """
    For a paper buy in `currency`: an exchange from the other currency covering what cash in
    `currency` lacks, at the latest saved rate (None when there's enough). Raises LedgerError
    if the other currency can't cover it.
    """
    txs = [to_tx(r) for r in p.transactions]
    rates = Rates(md, required=True)
    led = engine.replay(txs, p.base_currency, rates.fx, paper=True)
    short = needed - led.cash[currency]
    if short <= engine.CASH_EPS:
        return None
    src = engine.other(currency)
    pay = round(short * rates.fx(currency, src), 2) + 0.01
    if pay > led.cash[src] + engine.CASH_EPS:
        raise LedgerError(f"Not enough cash: this needs {needed:,.2f} {currency}; you have "
                          f"{led.cash[currency]:,.2f} {currency} and {led.cash[src]:,.2f} {src}.")
    return {"kind": "exchange", "day": day, "currency": src, "amount": pay, "quantity": round(pay * rates.fx(src, currency), 2),
            "note": f"Converted for a paper trade at US$1 = ${rates.usdcad():.4f}"}


def _tx_out(r: PortfolioTransaction) -> dict:
    return {"id": r.id, "kind": r.kind, "day": r.day.isoformat(), "ticker": r.ticker, "quantity": r.quantity,
            "price": r.price, "amount": r.amount, "fee": r.fee, "currency": r.currency, "note": r.note,
            "cash": to_tx(r).moves()}


def add(db: Session, md: MarketDataService, p: Portfolio, data: dict, *, commit: bool = True) -> PortfolioTransaction:
    """Checks an entry against the whole ledger, then saves it (or only flushes it, with commit=False,
    for a caller that saves several together). Raises LedgerError."""
    kind = data["kind"]
    if kind not in engine.KINDS:
        raise LedgerError(f"Unknown entry type: {kind}.")
    day = data["day"]
    if day > date.today():
        raise LedgerError("The date can't be in the future.")
    fee = float(data.get("fee") or 0.0)
    if fee < 0:
        raise LedgerError("The fee can't be negative.")
    ticker = quantity = price = amount = None
    if kind in ("buy", "sell"):
        try:
            ticker = validate_ticker(data.get("ticker") or "")
        except MarketDataError as exc:
            raise LedgerError(str(exc)) from exc
        if "." in ticker and not ticker.endswith(engine.CAD_SUFFIXES):
            raise LedgerError("Only US and Canadian listings are supported (.TO, .V, .NE and .CN for Canada).")
        quantity, price = data.get("quantity"), data.get("price")
        if not quantity or quantity <= 0 or not price or price <= 0:
            raise LedgerError("Enter a quantity and a price above zero.")
        currency = listing_currency(ticker)
        failed = ensure_prices(md, [ticker])
        if failed:
            raise LedgerError(failed[0]["error"])
    elif kind == "exchange":
        amount, quantity = data.get("amount"), data.get("quantity")
        if not amount or amount <= 0 or not quantity or quantity <= 0:
            raise LedgerError("Enter the amount exchanged and the amount received, both above zero.")
        currency = data.get("currency") or p.base_currency
    else:
        amount = data.get("amount")
        if not amount or amount <= 0:
            raise LedgerError("Enter an amount above zero.")
        currency = data.get("currency") or p.base_currency
        if kind == "dividend":
            ticker = validate_ticker(data["ticker"]) if data.get("ticker") else None
    if currency not in engine.CURRENCIES:
        raise LedgerError("Currency must be CAD or USD.")
    row = PortfolioTransaction(portfolio_id=p.id, kind=kind, day=day, ticker=ticker, quantity=quantity, price=price,
                               amount=amount, fee=fee if kind in ("buy", "sell") else 0.0, currency=currency,
                               note=(data.get("note") or "").strip()[:300])
    candidate = [to_tx(r) for r in p.transactions] + [to_tx(row)]
    if kind == "exchange":
        _check_rate(md, row)
    if needs_fx(p, candidate):
        ensure_prices(md, [FX_TICKER])
    engine.replay(candidate, p.base_currency, Rates(md, needs_fx(p, candidate)).fx, paper=p.kind == "paper")
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
        db.refresh(p)          # so the next check sees this entry
    return row

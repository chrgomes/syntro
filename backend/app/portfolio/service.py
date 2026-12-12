"""Portfolios: between the database, the market data service and the engine."""
from __future__ import annotations

import time
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..marketdata import MarketDataError, MarketDataService, validate_ticker
from ..models import (DismissedAction, PaperOrder, Portfolio, PortfolioTransaction, PredictionRun, PriceBar,
                      ScoreSnapshot, TradeNote)
from . import accounts, actions as corp, benchmark as bench_math, engine, importer, journal as jr, risk as risk_math
from .engine import FX_TICKER, LedgerError, Tx, listing_currency
from ..research.indicators import atr as atr_series, rsi as rsi_series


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
    return None if day is None else engine.shares(txs, before=day)


def summary(db: Session, md: MarketDataService, p: Portfolio) -> dict:
    """Headline numbers for the list page (errors are reported, not raised)."""
    txs = [to_tx(r) for r in p.transactions]
    base = {"id": p.id, "name": p.name, "baseCurrency": p.base_currency, "kind": p.kind, "note": p.note,
            "taxable": p.taxable, "accountType": p.account_type, "accountLabel": accounts.label(p.account_type),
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
           "taxable": p.taxable, "accountType": p.account_type, "accountLabel": accounts.label(p.account_type),
           "benchmark": p.benchmark or bench_math.DEFAULT[p.base_currency],
           "createdAt": p.created_at.isoformat() + "Z", "error": None, "pricesAsOf": None, "fxRate": None,
           "holdings": [], "cash": [], "summary": None, "byCurrency": [], "history": [],
           "transactions": [_tx_out(r) for r in reversed(rows)], "orders": orders(db, p)}
    try:
        rates = Rates(md, needs_fx(p, txs))
        led = engine.replay(txs, p.base_currency, rates.fx, paper=p.kind == "paper")
    except LedgerError as exc:
        out["error"] = str(exc)
        return out
    held = list(led.positions)
    last, prev, asof = latest_closes(db, held)
    val = engine.value(led, last, prev, rates.now(p.base_currency), held_before(txs, asof))
    hist = value_history(md, p, txs, rates)
    out.update(val)
    out["pricesAsOf"] = asof.isoformat() if asof else None
    out["fxRate"] = {"usdcad": rates.usdcad(), "asOf": rates.series.index[-1].date().isoformat()} \
        if not rates.series.empty else None
    out["history"] = [{"date": d.strftime("%Y-%m-%d"), "value": round(r.value, 2), "netDeposits": round(r.netDeposits, 2)}
                      for d, r in hist.iterrows()]
    return out


_no_actions: dict[str, float] = {}       # ticker -> when its dividends last failed to load, this process
NO_ACTIONS_RETRY = 15 * 60


def closes_before_dividends(md: MarketDataService, ticker: str, start: date | None) -> pd.Series:
    """Saved closes with the dividend adjustment taken out (dividends count when the ledger records
    them). Split-adjusted as saved. Falls back to the adjusted closes when dividends can't be loaded."""
    close = md.stored(ticker, start)["Close"]
    if close.empty or ticker == FX_TICKER or time.time() - _no_actions.get(ticker, 0) < NO_ACTIONS_RETRY:
        return close
    try:
        ev = md.actions(ticker)
    except MarketDataError:
        _no_actions[ticker] = time.time()
        return close
    md.rebase(ticker, ev)                       # closes saved before a later event are on an older basis
    full = md.stored(ticker)["Close"]           # later dividends scale earlier closes, so use them all
    raw = bench_math.unadjust(full, ev["Dividends"] if not ev.empty else pd.Series(dtype=float))
    return raw[raw.index >= close.index[0]]


def value_history(md: MarketDataService, p: Portfolio, txs: list[Tx], rates: "Rates") -> pd.DataFrame:
    """Daily value, cash and net deposits from the first entry (engine.history), valuing holdings at
    closes before dividends."""
    tickers = tickers_of(txs)
    start = txs and min(t.day for t in txs)
    closes = {t: closes_before_dividends(md, t, start) for t in tickers}
    ends = [c.index[-1].date() for c in closes.values() if not c.empty] + [t.day for t in txs]
    end = max(ends) if ends else date.today()
    return engine.history(txs, p.base_currency, closes, rates.series if not rates.series.empty else None, end)


def benchmark(md: MarketDataService, p: Portfolio, ticker: str | None) -> dict:
    """This portfolio against a benchmark (the saved one, or the default for its currency). Raises
    LedgerError."""
    ticker = ticker or p.benchmark or bench_math.DEFAULT[p.base_currency]
    try:
        ticker = validate_ticker(ticker)
    except MarketDataError as exc:
        raise LedgerError(str(exc)) from exc
    if "." in ticker and not ticker.endswith(engine.CAD_SUFFIXES):
        raise LedgerError("Only US and Canadian listings are supported as benchmarks.")
    txs = [to_tx(r) for r in p.transactions]
    currency = listing_currency(ticker)
    fx_needed = needs_fx(p, txs) or currency != p.base_currency
    if not txs:
        return {**bench_math.compare(pd.DataFrame(), pd.Series(dtype=float), ticker, bench_math.name_of(ticker)),
                "choices": [{"ticker": t, "name": n} for t, n in bench_math.CHOICES]}
    first = min(t.day for t in txs)
    cov = md.coverage([ticker]).get(ticker)
    if not cov or cov["first"] > first + timedelta(days=7):
        try:
            md.history(ticker, "10y" if (date.today() - first).days > 4 * 365 else "5y", fallback=False)
        except MarketDataError as exc:
            if not cov:
                raise LedgerError(str(exc)) from exc
    if fx_needed:
        ensure_fx_since(md, first)
    rates = Rates(md, fx_needed)
    engine.replay(txs, p.base_currency, rates.fx, paper=p.kind == "paper")
    hist = value_history(md, p, txs, rates)
    try:
        md.rebase(ticker, md.actions(ticker))
    except MarketDataError:
        pass
    bench = md.stored(ticker)["Close"]
    if currency != p.base_currency and not rates.series.empty:
        fx = rates.series.reindex(rates.series.index.union(bench.index)).ffill().bfill().reindex(bench.index)
        bench = bench * (fx if currency == "USD" else 1 / fx)
    out = bench_math.compare(hist, bench, ticker, bench_math.name_of(ticker))
    out["choices"] = [{"ticker": t, "name": n} for t, n in bench_math.CHOICES]
    out["saved"] = p.benchmark
    out["baseCurrency"] = p.base_currency
    return out


RECENT_ORDERS = 30


def order_out(o: PaperOrder) -> dict:
    return {"id": o.id, "side": o.side, "type": o.type, "ticker": o.ticker, "quantity": o.quantity, "price": o.price,
            "currency": listing_currency(o.ticker), "status": o.status,
            "expiresOn": o.expires_on.isoformat() if o.expires_on else None, "note": o.note,
            "createdAt": o.created_at.isoformat() + "Z", "closedAt": o.closed_at.isoformat() + "Z" if o.closed_at else None,
            "fillPrice": o.fill_price, "transactionId": o.transaction_id, "message": o.message,
            "lastPrice": o.last_price, "checkedAt": o.checked_at.isoformat() + "Z" if o.checked_at else None}


def orders(db: Session, p: Portfolio) -> dict:
    """Open orders (oldest first) and recently closed ones (newest first); none for tracked portfolios."""
    if p.kind != "paper":
        return {"open": [], "recent": []}
    open_ = db.scalars(select(PaperOrder).where(PaperOrder.portfolio_id == p.id, PaperOrder.status == "open")
                       .order_by(PaperOrder.id))
    recent = db.scalars(select(PaperOrder).where(PaperOrder.portfolio_id == p.id, PaperOrder.status != "open")
                        .order_by(PaperOrder.closed_at.desc(), PaperOrder.id.desc()).limit(RECENT_ORDERS))
    return {"open": [order_out(o) for o in open_], "recent": [order_out(o) for o in recent]}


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


def paper_trade(db: Session, md: MarketDataService, p: Portfolio, side: str, ticker: str, quantity: float,
                price: float, note: str) -> tuple[PortfolioTransaction, PortfolioTransaction | None]:
    """
    A paper buy or sell at `price`, today, with no fee. A buy in the other currency first converts
    what its cash lacks, saved in the same commit. Returns (trade, conversion or None). Raises
    LedgerError or MarketDataError, having rolled back.
    """
    try:
        # Fetch prices first: saving them commits, which mustn't happen between the two entries below
        failed = ensure_prices(md, [ticker, FX_TICKER])
        if failed and failed[0]["ticker"] == ticker:
            raise LedgerError(failed[0]["error"])
        currency = listing_currency(ticker)
        if currency != p.base_currency:
            md.refresh([FX_TICKER])        # today's rate for any conversion
        converted = None
        if side == "buy" and currency != p.base_currency:
            ex = exchange_for(md, p, currency, quantity * price, date.today())
            if ex:
                converted = add(db, md, p, ex, commit=False)
        row = add(db, md, p, {"kind": side, "day": date.today(), "ticker": ticker, "quantity": quantity,
                              "price": price, "fee": 0.0, "note": note})
    except (LedgerError, MarketDataError):
        db.rollback()
        raise
    return row, converted


def _tx_out(r: PortfolioTransaction) -> dict:
    return {"id": r.id, "kind": r.kind, "day": r.day.isoformat(), "ticker": r.ticker, "quantity": r.quantity,
            "price": r.price, "amount": r.amount, "fee": r.fee, "currency": r.currency, "note": r.note,
            "cash": to_tx(r).moves(), "journal": note_out(r.journal) if r.journal else None}


def build(md: MarketDataService, p: Portfolio, data: dict) -> PortfolioTransaction:
    """Checks one entry's own fields (not yet against the ledger) and returns it unsaved. Fetches
    prices for a stock not seen before. Raises LedgerError."""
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
    elif kind == "split":
        try:
            ticker = validate_ticker(data.get("ticker") or "")
        except MarketDataError as exc:
            raise LedgerError(str(exc)) from exc
        quantity = data.get("quantity")
        if not quantity or not engine.MIN_SPLIT <= quantity <= engine.MAX_SPLIT or abs(quantity - 1) < 1e-9:
            raise LedgerError("Enter the split ratio: new shares per old share, such as 4 for a 4-for-1 split "
                              "or 0.1 for a 1-for-10 consolidation.")
        currency = listing_currency(ticker)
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
            try:
                ticker = validate_ticker(data["ticker"]) if data.get("ticker") else None
            except MarketDataError as exc:
                raise LedgerError(str(exc)) from exc
    if currency not in engine.CURRENCIES:
        raise LedgerError("Currency must be CAD or USD.")
    row = PortfolioTransaction(portfolio_id=p.id, kind=kind, day=day, ticker=ticker, quantity=quantity, price=price,
                               amount=amount, fee=fee if kind in ("buy", "sell") else 0.0, currency=currency,
                               note=(data.get("note") or "").strip()[:300])
    if kind == "exchange":
        _check_rate(md, row)
    return row


_fx_tried: dict[str, date] = {}     # earliest day a USD/CAD fetch was tried for, this process


def ensure_fx_since(md: MarketDataService, day: date) -> None:
    """Fetches up to ten years of USD/CAD when the saved rates don't go back to `day` (once per
    process for a given depth: older entries use the earliest saved rate)."""
    cov = md.coverage([FX_TICKER]).get(FX_TICKER)
    if cov and cov["first"] <= day + timedelta(days=7):
        return
    tried = _fx_tried.get("day")
    if cov and tried and tried <= day:
        return
    _fx_tried["day"] = min(day, tried) if tried else day
    try:
        md.history(FX_TICKER, "10y" if (date.today() - day).days > 4 * 365 else "5y", fallback=False)
    except MarketDataError:
        pass                                     # Rates() says so if none is saved at all


def _replay_with(md: MarketDataService, p: Portfolio, new: list[PortfolioTransaction]) -> None:
    candidate = [to_tx(r) for r in p.transactions] + [to_tx(r) for r in new]
    if needs_fx(p, candidate):
        ensure_fx_since(md, min(t.day for t in candidate))
    engine.replay(candidate, p.base_currency, Rates(md, needs_fx(p, candidate)).fx, paper=p.kind == "paper")


def add(db: Session, md: MarketDataService, p: Portfolio, data: dict, *, commit: bool = True) -> PortfolioTransaction:
    """Checks an entry against the whole ledger, then saves it (or only flushes it, with commit=False,
    for a caller that saves several together). Raises LedgerError."""
    row = build(md, p, data)
    _replay_with(md, p, [row])
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
        db.refresh(p)          # so the next check sees this entry
    return row


def add_many(db: Session, md: MarketDataService, p: Portfolio, entries: list[tuple[str, dict]]) -> int:
    """Saves several entries at once, in the order given (each with a label for messages, such as
    "Line 12"), after checking each and then the whole ledger with all of them. All or nothing.
    Raises LedgerError."""
    rows = []
    for label, data in entries:
        try:
            rows.append(build(md, p, data))
        except LedgerError as exc:
            raise LedgerError(f"{label}: {exc}") from exc
    if rows:
        _replay_with(md, p, rows)
    for r in rows:
        db.add(r)
        db.flush()             # ids in this order, so same-day entries keep it in the ledger
    db.commit()
    return len(rows)


def import_preview(md: MarketDataService, p: Portfolio, frame: pd.DataFrame, opts: importer.Options) -> dict:
    """Parses a broker CSV into entries, marks those already in the ledger, and checks that each
    stock has prices (fetching them, as an entry would)."""
    parsed = importer.parse(frame, opts)
    rows: list[importer.Row] = parsed["rows"]
    existing = [importer.key(r.kind, r.day.isoformat(), r.ticker, r.quantity, r.price, r.amount)
                for r in p.transactions]
    importer.mark_duplicates(rows, existing)
    tickers = sorted({r.ticker for r in rows if r.status == "ok" and r.kind in ("buy", "sell") and r.ticker})
    bad: dict[str, str] = {}
    for t in tickers:
        try:
            validate_ticker(t)
        except MarketDataError as exc:
            bad[t] = str(exc)
    for f in ensure_prices(md, [t for t in tickers if t not in bad]):
        bad[f["ticker"]] = f["error"]
    future = date.today().isoformat()
    for r in rows:
        if r.status != "ok":
            continue
        if r.ticker in bad and r.kind in ("buy", "sell"):
            r.status, r.message = "error", f"{r.ticker}: {bad[r.ticker]}"
        elif r.day > future:
            r.status, r.message = "error", "The date is in the future."
    rows = importer.chronological(rows, parsed["order"])
    counts = {s: sum(1 for r in rows if r.status == s) for s in ("ok", "duplicate", "skipped", "error")}
    return {**parsed, "rows": [importer.out(r) for r in rows], "counts": counts}


# ---------- trade journal ----------
SNAPSHOT_LOOKBACK = timedelta(days=7)      # a score or forecast this recent counts as the day's


def note_out(n: TradeNote) -> dict:
    return {"setup": n.setup, "reason": n.reason, "stop": n.stop, "target": n.target, "confidence": n.confidence,
            "lesson": n.lesson, "snapshot": n.snapshot, "updatedAt": n.updated_at.isoformat() + "Z"}


def snapshot(db: Session, md: MarketDataService, ticker: str, day: date) -> dict:
    """What the tools said about a stock on a day: the close, RSI(14), trend against the 50- and
    200-day averages, the opportunity score and the latest forecast (each from the week before, if any)."""
    out: dict = {"day": day.isoformat(), "close": None, "rsi": None, "trend": None, "score": None, "forecast": None}
    close = md.stored(ticker, day - timedelta(days=420))["Close"]
    close = close[close.index <= pd.Timestamp(day)]
    if len(close):
        out["close"] = float(close.iloc[-1])
        r = rsi_series(close).dropna()
        out["rsi"] = round(float(r.iloc[-1]), 1) if len(r) else None
        above = [float(close.iloc[-1]) > float(close.tail(n).mean()) for n in (50, 200) if len(close) >= n]
        if len(above) == 2:
            out["trend"] = "up" if all(above) else "down" if not any(above) else "mixed"
    s = db.scalars(select(ScoreSnapshot).where(ScoreSnapshot.ticker == ticker, ScoreSnapshot.day <= day,
                                               ScoreSnapshot.day >= day - SNAPSHOT_LOOKBACK)
                   .order_by(ScoreSnapshot.day.desc()).limit(1)).first()
    if s:
        out["score"] = round(s.score, 1)
        out["scoreDay"] = s.day.isoformat()
    run = db.scalars(select(PredictionRun).where(
        PredictionRun.ticker == ticker, PredictionRun.source == "live", PredictionRun.archived_at.is_(None),
        PredictionRun.last_date <= day, PredictionRun.last_date >= day - SNAPSHOT_LOOKBACK)
        .order_by(PredictionRun.last_date.desc(), PredictionRun.id.desc()).limit(1)).first()
    if run:
        out["forecast"] = {"direction": run.direction, "confidence": run.confidence, "price": run.forecast_price,
                           "lastClose": run.last_close, "day": run.last_date.isoformat(), "verdict": run.verdict}
    return out


NOTE_FIELDS = ("setup", "reason", "stop", "target", "confidence", "lesson")


def check_note(kind: str, price: float, data: dict) -> dict:
    """A journal note's fields, cleaned and checked against the trade. Raises LedgerError."""
    if kind not in ("buy", "sell"):
        raise LedgerError("Only buys and sells can have journal notes.")
    out = {k: (data.get(k) or "").strip() for k in ("setup", "reason", "lesson")}
    out["setup"] = out["setup"][:40]
    out["confidence"] = data.get("confidence")
    stop, target = data.get("stop"), data.get("target")
    if kind == "sell":
        stop = target = None
    elif stop is not None and stop >= price:
        raise LedgerError(f"The stop ({stop:,.2f}) should be below the buy price ({price:,.2f}).")
    elif target is not None and target <= price:
        raise LedgerError(f"The target ({target:,.2f}) should be above the buy price ({price:,.2f}).")
    out["stop"], out["target"] = stop, target
    return out


def save_note(db: Session, md: MarketDataService, row: PortfolioTransaction, data: dict) -> TradeNote:
    """Adds or updates the journal note on a buy or sell (the snapshot is taken once). Raises LedgerError."""
    clean = check_note(row.kind, row.price or 0.0, data)
    n = row.journal
    if n is None:
        n = TradeNote(snapshot=snapshot(db, md, row.ticker, row.day) if row.kind == "buy" else None)
        row.journal = n
    for k, v in clean.items():
        setattr(n, k, v)
    db.commit()
    return n


def journal(db: Session, md: MarketDataService, portfolio_id: int | None = None) -> dict:
    """Every trade with its notes and result, across portfolios (or one), and statistics."""
    every = list(db.scalars(select(Portfolio).order_by(Portfolio.created_at, Portfolio.id)))
    portfolios = [p for p in every if not portfolio_id or p.id == portfolio_id]
    if any(p.base_currency != "CAD" for p in portfolios):
        ensure_prices(md, [FX_TICKER])          # totals are in CAD
    cad = Rates(md, required=False)
    rows, setups, errors = [], set(), []
    for p in portfolios:
        txs = [to_tx(r) for r in p.transactions]
        notes = {r.id: jr.Note(**{k: getattr(r.journal, k) for k in (*NOTE_FIELDS, "snapshot")})
                 for r in p.transactions if r.journal}
        setups |= {n.setup for n in notes.values() if n.setup}
        if not any(t.kind == "buy" for t in txs):
            continue
        try:
            rates = Rates(md, needs_fx(p, txs))
        except LedgerError as exc:
            errors.append({"portfolio": p.name, "error": str(exc)})
            continue
        held = tickers_of([t for t in txs if t.kind == "buy"])
        start = min(t.day for t in txs)
        closes = {t: closes_before_dividends(md, t, start) for t in held}
        last, _, _ = latest_closes(db, held)
        base = p.base_currency
        to_base = lambda c, d, base=base, rates=rates: rates.fx(c, base, d)  # noqa: E731
        to_cad = cad.fx(base, "CAD")
        for t in jr.trades(txs, notes, to_base, closes, last, date.today()):
            t.update(portfolioId=p.id, portfolio=p.name, baseCurrency=base,
                     gainCad=(t["gain"] or 0.0) * to_cad, extraLossCad=(t["extraLoss"] or 0.0) * to_cad)
            rows.append(t)
    rows.sort(key=lambda r: (r["opened"], r["ticker"]), reverse=True)
    return {"trades": rows, "stats": jr.stats(rows), "setups": sorted(setups, key=str.lower),
            "portfolios": [{"id": p.id, "name": p.name, "kind": p.kind} for p in every],
            "errors": errors}


# ---------- dividends and splits ----------
def actions(md: MarketDataService, p: Portfolio) -> dict:
    """Dividends and splits from the market data that this portfolio's ledger doesn't have yet."""
    txs = [to_tx(r) for r in p.transactions]
    events, failed = {}, []
    for t in sorted({t.ticker for t in txs if t.kind == "buy"}):
        try:
            events[t] = md.actions(t)
        except MarketDataError as exc:
            failed.append({"ticker": t, "error": str(exc)})
    dismissed = {corp.Dismissed(d.ticker, d.kind, d.day) for d in p.dismissed_actions}
    out = corp.suggest(txs, events, dismissed, date.today())
    return {**out, "failed": failed, "dismissed": len(p.dismissed_actions), "source": md.provider.label}


def apply_actions(db: Session, md: MarketDataService, p: Portfolio, picks: list[dict]) -> int:
    """Adds the chosen suggestions (each {id, day?, withholding?}), all or nothing. A split in a
    paper portfolio also adjusts its open orders for that stock. Raises LedgerError."""
    found = {s["id"]: s for s in actions(md, p)["items"]}
    entries = []
    for pick in picks:
        item = found.get(pick["id"])
        if not item:
            raise LedgerError("A suggestion is no longer there (already added or dismissed). Reload and try again.")
        if pick.get("day") and pick["day"] < date.fromisoformat(item["day"]) - timedelta(days=7):
            raise LedgerError(f"{item['ticker']}: the date can't be more than a week before the ex-date.")
        label = f"{item['ticker']} {item['kind']} of {item['day']}"
        entries.append((label, corp.entry(item, day=pick.get("day"), withholding=pick.get("withholding"))))
    entries.sort(key=lambda e: (e[1]["day"], e[1]["kind"] != "split"))
    n = add_many(db, md, p, entries)
    if p.kind == "paper":
        for _, e in entries:
            if e["kind"] == "split":
                for o in db.scalars(select(PaperOrder).where(PaperOrder.portfolio_id == p.id,
                                                             PaperOrder.status == "open", PaperOrder.ticker == e["ticker"])):
                    o.quantity *= e["quantity"]
                    o.price /= e["quantity"]
        db.commit()
    return n


def dismiss_actions(db: Session, md: MarketDataService, p: Portfolio, ids: list[str]) -> int:
    found = {s["id"]: s for s in actions(md, p)["items"]}
    n = 0
    for i in ids:
        item = found.get(i)
        if item:
            db.add(DismissedAction(portfolio_id=p.id, ticker=item["ticker"], kind=item["kind"],
                                   day=date.fromisoformat(item["day"])))
            n += 1
    db.commit()
    return n


def restore_actions(db: Session, p: Portfolio) -> int:
    """Brings back every dismissed suggestion."""
    n = len(p.dismissed_actions)
    for d in list(p.dismissed_actions):
        db.delete(d)
    db.commit()
    return n


# ---------- risk ----------
_deep_fetched: set[str] = set()       # tickers already fetched back to the earliest stress test, this process


def ensure_deep(md: MarketDataService, tickers: list[str]) -> None:
    """Fetches ten years for tickers whose saved prices don't reach the earliest stress test.
    A stock listed since then is fetched once per process, then left as it is."""
    cov = md.coverage(tickers)
    for t in tickers:
        c = cov.get(t)
        if t in _deep_fetched or (c and c["first"] <= risk_math.EARLIEST):
            continue
        try:
            md.history(t, "10y", fallback=False)
        except MarketDataError:
            pass                       # stress tests estimate what they can't replay
        _deep_fetched.add(t)


def _valued(db: Session, md: MarketDataService, p: Portfolio):
    txs = [to_tx(r) for r in p.transactions]
    rates = Rates(md, needs_fx(p, txs))
    led = engine.replay(txs, p.base_currency, rates.fx, paper=p.kind == "paper")
    last, prev, asof = latest_closes(db, list(led.positions))
    val = engine.value(led, last, prev, rates.now(p.base_currency), held_before(txs, asof))
    return led, val, rates


def risk(db: Session, md: MarketDataService, p: Portfolio) -> dict:
    """VaR, risk contributions, stress tests and shocks for today's holdings. Raises LedgerError."""
    led, _, _ = _valued(db, md, p)
    held = list(led.positions)
    benches = list(risk_math.BENCHMARK.values())
    ensure_deep(md, held + benches + [FX_TICKER])
    led, val, rates = _valued(db, md, p)           # again: the fetch may have added newer closes
    closes = {t: md.stored(t)["Close"] for t in held}
    bench = {b: md.stored(b)["Close"] for b in benches}
    cash = {c["currency"]: c["amountBase"] for c in val["cash"]}
    out = risk_math.analyze(val["holdings"], val["summary"]["totalValue"], cash, p.base_currency, closes,
                            rates.series if not rates.series.empty else None, bench)
    out["pricesAsOf"] = max((c.index[-1].date() for c in closes.values() if not c.empty), default=None)
    return out


def size(db: Session, md: MarketDataService, p: Portfolio, ticker: str, *, risk_pct: float, max_pct: float,
         atr_mult: float, entry: float | None, stop: float | None) -> dict:
    """Position size for a new buy of `ticker` in this portfolio. Raises LedgerError."""
    try:
        ticker = validate_ticker(ticker)
    except MarketDataError as exc:
        raise LedgerError(str(exc)) from exc
    failed = ensure_prices(md, [ticker])
    if failed:
        raise LedgerError(failed[0]["error"])
    currency = listing_currency(ticker)
    if currency != p.base_currency:
        ensure_prices(md, [FX_TICKER])
    _, val, rates = _valued(db, md, p)
    total = val["summary"]["totalValue"]
    if total <= 0:
        raise LedgerError("The portfolio has no value to size a position against.")
    frame = md.stored(ticker).tail(300)
    a = atr_series(frame["High"], frame["Low"], frame["Close"]).dropna()
    atr_now = float(a.iloc[-1]) if len(a) else None
    last = float(frame["Close"].iloc[-1])
    entry = entry or last
    if stop is None:
        if atr_now is None:
            raise LedgerError("Not enough saved prices for the ATR: enter a stop price.")
        stop = entry - atr_mult * atr_now
    fx = rates.fx(currency, p.base_currency)
    try:
        result = risk_math.size(total=total, entry=entry, stop=stop, fx=fx, risk_pct=risk_pct, max_pct=max_pct,
                                cash_base=val["summary"]["cashValue"] if p.kind == "paper" else None)
    except ValueError as exc:
        raise LedgerError(str(exc)) from exc
    return {"ticker": ticker, "currency": currency, "baseCurrency": p.base_currency, "totalValue": total,
            "cashValue": val["summary"]["cashValue"], "lastClose": last, "lastDay": frame.index[-1].date().isoformat(),
            "atr": atr_now, "atrMult": atr_mult, "entry": entry, "stop": stop, "fx": fx,
            "riskPct": risk_pct, "maxPct": max_pct, **result}

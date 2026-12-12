"""
The pre-trade check: what a buy or sell would do to a portfolio before it's made. Compares the
portfolio now with the portfolio after the trade (at the latest close, or the price given):
the stock's weight, the largest holdings, sectors, currencies, cash, volatility and value at risk,
and the target allocation; then lists checks worth reading first: concentration, cash, earnings or
an ex-dividend date close by, what the scores and forecast say, and for a sale the gain it
realizes and the superficial-loss rule.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..marketdata import MarketDataError, MarketDataService, validate_ticker
from ..models import Portfolio
from ..research.universe import BY_TICKER, SECTOR_BY_KEY
from . import accounts, engine, risk as risk_math
from .engine import FX_TICKER, LedgerError, Tx, listing_currency
from .service import Rates, ensure_prices, latest_closes, needs_fx, snapshot, to_tx

MAX_POSITION = 0.20          # one stock above this share of the portfolio is flagged
MAX_SECTOR = 0.40
SOON = 14                    # days: an earnings or ex-dividend date this close is mentioned
WASH = 30                    # superficial-loss window, days either side
TOP = 8


def _sector(md: MarketDataService, ticker: str, cache: dict[str, str]) -> str:
    if ticker in cache:
        return cache[ticker]
    m = BY_TICKER.get(ticker)
    if m and m.sector:
        label = SECTOR_BY_KEY[m.sector].label if m.kind == "stock" else f"{SECTOR_BY_KEY[m.sector].label} (fund)"
    elif m and m.kind == "index":
        label = "Broad market fund"
    else:
        try:
            p = md.profile(ticker)
            label = p.get("sector") or ("Fund" if (p.get("type") or "") in ("etf", "mutualfund") else "Unknown")
        except MarketDataError:
            label = "Unknown"
    cache[ticker] = label
    return label


def _state(val: dict, base: str, md: MarketDataService, sectors: dict[str, str], closes: dict, fx, bench: dict) -> dict:
    s = val["summary"]
    total = s["totalValue"]
    hold = sorted((h for h in val["holdings"] if h["marketValueBase"] is not None), key=lambda h: -h["marketValueBase"])
    by_sector: dict[str, float] = {}
    for h in hold:
        k = _sector(md, h["ticker"], sectors)
        by_sector[k] = by_sector.get(k, 0.0) + h["marketValueBase"]
    cash = {c["currency"]: c["amountBase"] for c in val["cash"]}
    risk = risk_math.analyze(hold, total, cash, base, {h["ticker"]: closes.get(h["ticker"]) for h in hold}, fx, bench)
    var = (risk.get("var") or {}).get("95")
    return {
        "total": total, "cash": s["cashValue"], "cashByCurrency": [{"currency": c["currency"], "amount": c["amount"]} for c in val["cash"]],
        "holdings": len(hold),
        "weights": {h["ticker"]: h["weight"] for h in hold},
        "largest": {"ticker": hold[0]["ticker"], "weight": hold[0]["weight"]} if hold else None,
        "top5": sum(h["weight"] or 0 for h in hold[:5]),
        "sectors": {k: v / total for k, v in by_sector.items()} if total > 0 else {},
        "currencies": {x["currency"]: x["weight"] for x in val["byCurrency"]},
        "volatility": risk.get("volatility"), "beta": risk.get("beta"),
        "var95": var["var1d"] if var else None, "var95Pct": var["var1dPct"] if var else None,
    }


def check(db: Session, md: MarketDataService, p: Portfolio, side: str, ticker: str, quantity: float,
          price: float | None = None, fee: float = 0.0, today: date | None = None) -> dict:
    """Raises LedgerError for a trade the ledger can't take (selling more than held, a bad ticker)."""
    today = today or date.today()
    try:
        ticker = validate_ticker(ticker)
    except MarketDataError as exc:
        raise LedgerError(str(exc)) from exc
    if "." in ticker and not ticker.endswith(engine.CAD_SUFFIXES):
        raise LedgerError("Only US and Canadian listings are supported (.TO, .V, .NE and .CN for Canada).")
    currency = listing_currency(ticker)
    failed = ensure_prices(md, [ticker])
    if failed:
        raise LedgerError(failed[0]["error"])
    txs = [to_tx(r) for r in p.transactions]
    trade = Tx(kind=side, day=today, currency=currency, ticker=ticker, quantity=quantity, price=0.0, fee=fee)
    if needs_fx(p, txs + [trade]):
        ensure_prices(md, [FX_TICKER])
    held_now = engine.shares(txs)
    last, _, asof = latest_closes(db, sorted(set(held_now) | {ticker}))
    source = "given"
    if not price:
        price, source = last.get(ticker), "close"
        if p.kind == "paper":
            try:
                price, source = md.quote(ticker)["price"], "live"
            except MarketDataError:
                pass
    if not price:
        raise LedgerError(f"No price for {ticker} yet.")
    trade.price = price
    last = {**last, ticker: price}
    rates = Rates(md, needs_fx(p, txs + [trade]))
    before = engine.replay(txs, p.base_currency, rates.fx)
    after = engine.replay(txs + [trade], p.base_currency, rates.fx)     # raises for an oversized sale
    now = rates.now(p.base_currency)
    v_before = engine.value(before, last, {}, now)
    v_after = engine.value(after, last, {}, now)
    tickers = sorted(set(before.positions) | set(after.positions))
    closes = {t: md.stored(t)["Close"] for t in tickers}
    bench = {b: md.stored(b)["Close"] for b in risk_math.BENCHMARK.values()}
    fx = rates.series if not rates.series.empty else None
    sectors: dict[str, str] = {}
    b, a = (_state(v, p.base_currency, md, sectors, closes, fx, bench) for v in (v_before, v_after))
    value_base = quantity * price * now(currency)

    checks: list[dict] = []

    def add(level: str, text: str) -> None:
        checks.append({"level": level, "text": text})

    w_after = a["weights"].get(ticker, 0.0) or 0.0
    w_before = b["weights"].get(ticker, 0.0) or 0.0
    if side == "buy" and w_after > MAX_POSITION:
        add("warn", f"{ticker} would be {w_after:.0%} of the portfolio, above {MAX_POSITION:.0%}.")
    sector = _sector(md, ticker, sectors)
    s_after = a["sectors"].get(sector, 0.0)
    if side == "buy" and s_after > MAX_SECTOR and sector not in ("Unknown", "Broad market fund"):
        add("warn", f"{sector} would be {s_after:.0%} of the portfolio.")
    cash_after = {c["currency"]: c["amount"] for c in a["cashByCurrency"]}
    if a["cash"] < -0.005:
        add("bad" if p.kind == "paper" else "warn",
            "Not enough cash: this would leave cash below zero." if p.kind == "paper"
            else "Cash goes below zero: add the deposit that pays for this, so cash is tracked.")
    elif side == "buy" and cash_after.get(currency, 0.0) < -0.005:
        add("info", f"Needs about {-cash_after[currency]:,.2f} {currency} more: convert it from "
                    f"{engine.other(currency)} cash first" + (" (paper trades do this for you)." if p.kind == "paper" else "."))
    if b["volatility"] is not None and a["volatility"] is not None:
        dv = a["volatility"] - b["volatility"]
        if abs(dv) >= 0.005:
            add("warn" if dv > 0.03 else "info",
                f"Volatility goes from {b['volatility']:.1%} to {a['volatility']:.1%} a year.")
    targets = {t.ticker: t.weight for t in p.targets}
    if ticker in targets:
        tw = targets[ticker]
        before_gap, after_gap = abs(w_before - tw), abs(w_after - tw)
        add("info" if after_gap <= before_gap else "warn",
            f"Target for {ticker} is {tw:.0%}: from {w_before:.1%} now to {w_after:.1%} after"
            + (" (nearer the target)." if after_gap < before_gap else " (further from the target)." if after_gap > before_gap else "."))
    elif targets and side == "buy":
        add("info", f"{ticker} has no target in this portfolio's allocation.")

    realized = after.realized_base - before.realized_base
    taxable = p.kind == "tracked" and p.taxable
    if side == "sell":
        word = "gain" if realized >= 0 else "loss"
        if taxable:
            add("info", f"Realizes a capital {word} of about {abs(realized):,.2f} {p.base_currency} at average cost"
                        " (the tax report pools the cost across taxable accounts).")
            if realized < 0:
                lo = today - timedelta(days=WASH)
                recent = [t for q in db.scalars(select(Portfolio).where(Portfolio.kind == "tracked"))
                          for t in (to_tx(r) for r in q.transactions)
                          if t.kind == "buy" and t.ticker == ticker and lo <= t.day <= today]
                if recent:
                    add("warn", f"{ticker} was bought in the last {WASH} days: if shares are still held 30 days after this "
                                "sale, the loss is a superficial loss and denied (added to their cost instead).")
                else:
                    add("info", f"Don't buy {ticker} back within {WASH} days, in any account, or the loss is denied.")
        else:
            add("info", f"{'Realizes' if p.kind == 'paper' else 'Inside this registered account, no tax on'} "
                        f"a {word} of about {abs(realized):,.2f} {p.base_currency}.")
        if quantity >= held_now.get(ticker, 0.0) - 1e-9:
            add("info", f"Sells the whole {ticker} position.")
    try:
        cal = md.calendar(ticker)
    except MarketDataError:
        cal = {}
    for d in cal.get("earnings") or []:
        if today <= d <= today + timedelta(days=SOON):
            add("warn", f"{ticker} reports earnings on {d:%b} {d.day} ({(d - today).days} days): the price can jump either way.")
            break
    ex = cal.get("exDividend")
    if ex and today < ex <= today + timedelta(days=SOON):
        add("info", f"Goes ex-dividend on {ex:%b} {ex.day}: " +
            ("shares bought before then get the dividend." if side == "buy" else "shares sold before then don't get it."))
    snap = snapshot(db, md, ticker, today)
    if side == "buy":
        if snap.get("rsi") is not None and snap["rsi"] >= 70:
            add("warn", f"RSI is {snap['rsi']:.0f}: overbought after a strong run.")
        if snap.get("trend") == "down":
            add("warn", "Below both its 50- and 200-day averages: the trend is down.")
        if snap.get("score") is not None and snap["score"] < 40:
            add("warn", f"Opportunity score is weak ({snap['score']:.0f}).")
        f = snap.get("forecast")
        if f and f["direction"] == "down":
            add("info", f"The latest forecast ({f['day']}) calls it down, {f['confidence']:.0%} sure.")
    if not any(c["level"] in ("warn", "bad") for c in checks):
        add("ok", "Nothing stands out.")

    rows = []
    for t in sorted(set(b["weights"]) | set(a["weights"]), key=lambda t: -(a["weights"].get(t) or 0))[:TOP]:
        rows.append({"ticker": t, "before": b["weights"].get(t), "after": a["weights"].get(t), "trade": t == ticker})
    if ticker not in {r["ticker"] for r in rows}:
        rows.append({"ticker": ticker, "before": b["weights"].get(ticker), "after": a["weights"].get(ticker), "trade": True})
    sec = sorted(set(b["sectors"]) | set(a["sectors"]), key=lambda k: -(a["sectors"].get(k) or 0))
    order = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    return {
        "trade": {"side": side, "ticker": ticker, "quantity": quantity, "price": price, "priceSource": source,
                  "currency": currency, "fee": fee, "valueBase": value_base, "realized": realized if side == "sell" else None,
                  "sector": sector},
        "baseCurrency": p.base_currency, "accountLabel": accounts.label(p.account_type) if p.kind == "tracked" else "Paper",
        "pricesAsOf": asof.isoformat() if asof else None,
        "before": {k: v for k, v in b.items() if k not in ("weights", "sectors")},
        "after": {k: v for k, v in a.items() if k not in ("weights", "sectors")},
        "weights": rows,
        "sectors": [{"sector": k, "before": b["sectors"].get(k), "after": a["sectors"].get(k)} for k in sec],
        "checks": sorted(checks, key=lambda c: order[c["level"]]),
        "snapshot": snap,
    }

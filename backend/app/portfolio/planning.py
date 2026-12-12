"""
Account types and contribution room, target allocations and rebalancing, dividend income, and the
combined view of every portfolio: between the database, the market data and the pure modules
(accounts, rebalance, income).
"""
from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..marketdata import MarketDataError, MarketDataService, validate_ticker
from ..models import ContributionRoom, Portfolio, PortfolioTarget
from . import accounts, engine, income as inc, rebalance as rb
from .engine import FX_TICKER, LedgerError, listing_currency
from .service import (Rates, _valued, ensure_prices, latest_closes, needs_fx, to_tx, tickers_of, value_history)

MAX_TARGETS = 60


# ---------- account types ----------
def set_account_type(p: Portfolio, kind: str) -> None:
    if kind not in accounts.TYPES:
        raise LedgerError(f"Unknown account type: {kind}.")
    p.account_type = kind
    p.taxable = accounts.is_taxable(kind)


def account_out(p: Portfolio) -> dict:
    return {"accountType": p.account_type, "accountLabel": accounts.label(p.account_type)}


# ---------- contribution room ----------
def _flows(p: Portfolio, rates: Rates) -> list[accounts.Flow]:
    out = []
    for r in p.transactions:
        if r.kind in ("deposit", "withdraw"):
            sign = 1 if r.kind == "deposit" else -1
            out.append(accounts.Flow(r.day, sign * r.amount * rates.fx(r.currency, "CAD", r.day), sign * r.amount,
                                     r.currency, p.id, r.id))
    return out


def room(db: Session, md: MarketDataService, today: date | None = None) -> list[dict]:
    """Room for each account type that has a tracked portfolio or a saved starting figure."""
    today = today or date.today()
    saved = {r.account_type: r for r in db.scalars(select(ContributionRoom))}
    ports = db.scalars(select(Portfolio).where(Portfolio.kind == "tracked",
                                               Portfolio.account_type.in_(accounts.ROOM_TYPES))
                       .order_by(Portfolio.id)).all()
    usd = any(r.currency == "USD" and r.kind in ("deposit", "withdraw") for p in ports for r in p.transactions)
    if usd:
        ensure_prices(md, [FX_TICKER])
    rates = Rates(md, required=False)
    out = []
    for kind in accounts.ROOM_TYPES:
        mine = [p for p in ports if p.account_type == kind]
        rec = saved.get(kind)
        if not mine and not rec:
            continue
        flows = [f for p in mine for f in _flows(p, rates)]
        if rec:
            r = accounts.room(kind, rec.amount, rec.as_of, flows, today, rec.lifetime)
        else:
            r = accounts.room(kind, 0.0, accounts.default_as_of(today), flows, today)
            r.update(room=None, over=0.0, penalty=None, nextYear=None, start=None, asOf=None)
        r["set"] = rec is not None
        r["savedLifetime"] = rec.lifetime if rec else None
        r["accounts"] = [{"id": p.id, "name": p.name} for p in mine]
        out.append(r)
    return out


def save_room(db: Session, kind: str, amount: float, as_of: date, lifetime: float | None) -> None:
    if kind not in accounts.ROOM_TYPES:
        raise LedgerError("Contribution room is tracked for TFSA, RRSP and FHSA accounts.")
    if as_of > date.today():
        raise LedgerError("The date can't be in the future.")
    rec = db.get(ContributionRoom, kind) or ContributionRoom(account_type=kind)
    rec.amount, rec.as_of = amount, as_of
    rec.lifetime = lifetime if kind == "fhsa" else None
    db.add(rec)
    db.commit()


# ---------- targets and rebalancing ----------
def targets_out(p: Portfolio) -> dict:
    return {"targets": [{"ticker": t.ticker, "weight": t.weight} for t in p.targets if t.ticker != rb.CASH],
            "cash": next((t.weight for t in p.targets if t.ticker == rb.CASH), None),
            "band": p.rebalance_band}


def save_targets(db: Session, md: MarketDataService, p: Portfolio, items: list[dict], cash: float | None,
                 band: float | None) -> None:
    """Replaces the targets. Weights are fractions of the whole; together at most 100%. Raises LedgerError."""
    clean: dict[str, float] = {}
    for it in items:
        try:
            t = validate_ticker(it["ticker"])
        except MarketDataError as exc:
            raise LedgerError(str(exc)) from exc
        if "." in t and not t.endswith(engine.CAD_SUFFIXES):
            raise LedgerError("Only US and Canadian listings are supported (.TO, .V, .NE and .CN for Canada).")
        if t in clean:
            raise LedgerError(f"{t} is listed twice.")
        if it["weight"] > 0:
            clean[t] = float(it["weight"])
    if len(clean) > MAX_TARGETS:
        raise LedgerError(f"At most {MAX_TARGETS} targets.")
    if sum(clean.values()) + (cash or 0.0) > 1 + 1e-6:
        raise LedgerError(f"The targets add up to {100 * (sum(clean.values()) + (cash or 0)):.1f}%: keep them to 100% or less.")
    held = set(tickers_of([to_tx(r) for r in p.transactions]))
    failed = ensure_prices(md, [t for t in clean if t not in held])
    if failed:
        raise LedgerError(f"{failed[0]['ticker']}: {failed[0]['error']}")
    p.targets.clear()
    db.flush()
    for t, w in clean.items():
        p.targets.append(PortfolioTarget(ticker=t, weight=w))
    if cash:
        p.targets.append(PortfolioTarget(ticker=rb.CASH, weight=float(cash)))
    if band is not None:
        p.rebalance_band = band
    db.commit()


def rebalance(db: Session, md: MarketDataService, p: Portfolio, *, mode: str, new_cash: float, whole: bool) -> dict:
    """The rebalancing plan against the saved targets. Raises LedgerError."""
    led, val, rates = _valued(db, md, p)
    saved = targets_out(p)
    want = {t["ticker"]: t["weight"] for t in saved["targets"]}
    if saved["cash"]:
        want[rb.CASH] = saved["cash"]
    if any(listing_currency(t) != p.base_currency for t in want if t != rb.CASH):
        ensure_prices(md, [FX_TICKER])
    extra = [t for t in want if t != rb.CASH and t not in led.positions]
    ensure_prices(md, extra)
    last, _, _ = latest_closes(db, extra)
    fx_now = rates.now(p.base_currency)
    lines = [rb.Line(h["ticker"], h["currency"], h["quantity"], h["price"] or 0.0, fx_now(h["currency"]))
             for h in val["holdings"]]
    lines += [rb.Line(t, listing_currency(t), 0.0, last.get(t, 0.0), fx_now(listing_currency(t))) for t in extra]
    cash = {c["currency"]: c["amountBase"] for c in val["cash"]}
    out = rb.plan(lines, cash, p.base_currency, want, mode=mode, new_cash=new_cash, whole=whole, band=p.rebalance_band)
    out["baseCurrency"] = p.base_currency
    out["hasTargets"] = bool(want)
    return out


# ---------- dividend income ----------
def schedules(md: MarketDataService, tickers: list[str], today: date) -> tuple[dict[str, dict | None], list[dict]]:
    out, failed = {}, []
    for t in tickers:
        try:
            ev = md.actions(t)
        except MarketDataError as exc:
            failed.append({"ticker": t, "error": str(exc)})
            out[t] = None
            continue
        out[t] = inc.schedule(ev["Dividends"] if not ev.empty else pd.Series(dtype=float), today)
    return out, failed


def _received(ps: list[Portfolio], rates: Rates, currency: str, today: date) -> dict[str, float]:
    divs = [(r.day, r.currency, r.amount, r.ticker) for p in ps for r in p.transactions if r.kind == "dividend"]
    return inc.received(divs, lambda c, d: rates.fx(c, currency, d), today)


def _withholding(p: Portfolio) -> float:
    if p.kind == "paper":
        return accounts.TYPES["taxable"]["usWithholding"]
    return accounts.TYPES.get(p.account_type, accounts.TYPES["registered"])["usWithholding"]


def _income(ps_holdings: list[tuple[Portfolio, list[dict], float]], ps: list[Portfolio], rates: Rates, currency: str,
            md: MarketDataService, today: date) -> dict:
    """ps_holdings: (portfolio, its holdings, base -> reporting rate)."""
    tickers = sorted({h["ticker"] for _, hs, _ in ps_holdings for h in hs})
    scheds, failed = schedules(md, tickers, today)
    holdings = []
    for p, hs, conv in ps_holdings:
        for h in hs:
            holdings.append({"ticker": h["ticker"], "currency": h["currency"], "quantity": h["quantity"],
                             "fx": rates.fx(h["currency"], currency), "costBase": h["costBase"] * conv,
                             "marketValueBase": (h["marketValueBase"] or 0.0) * conv, "withholding": _withholding(p),
                             "portfolio": {"id": p.id, "name": p.name}})
    out = inc.forecast(holdings, scheds, today)
    got = _received(ps, rates, currency, today)
    out["received"] = [{"month": m, "amount": v} for m, v in got.items()]
    out["receivedLastYear"] = sum(list(got.values())[-12:])
    out["failed"] = failed
    out["currency"] = currency
    return out


def portfolio_income(db: Session, md: MarketDataService, p: Portfolio, today: date | None = None) -> dict:
    """Dividends received by month and expected over the next year. Raises LedgerError."""
    today = today or date.today()
    _, val, rates = _valued(db, md, p)
    out = _income([(p, val["holdings"], 1.0)], [p], rates, p.base_currency, md, today)
    out["accountType"] = p.account_type if p.kind == "tracked" else None
    return out


# ---------- every portfolio together ----------
WEEK = 7


def week_change(hist: pd.DataFrame, today: date, days: int = WEEK) -> float:
    """Gain over the last `days` days (value change less money put in), from a value history."""
    cut = pd.Timestamp(today - pd.Timedelta(days=days))
    then = hist[hist.index <= cut]
    v0, n0 = (float(then["value"].iloc[-1]), float(then["netDeposits"].iloc[-1])) if len(then) else (0.0, 0.0)
    return float(hist["value"].iloc[-1]) - v0 - (float(hist["netDeposits"].iloc[-1]) - n0)


def _in(series: pd.Series, usdcad: pd.Series, frm: str, to: str) -> pd.Series:
    if frm == to or usdcad.empty:
        return series
    fx = usdcad.reindex(usdcad.index.union(series.index)).ffill().bfill().reindex(series.index)
    return series * fx if frm == "USD" else series / fx


def overview(db: Session, md: MarketDataService, currency: str = "CAD", include_paper: bool = False,
             today: date | None = None) -> dict:
    """Every tracked portfolio (and the paper ones, if asked) added up in one currency."""
    today = today or date.today()
    stmt = select(Portfolio).order_by(Portfolio.created_at, Portfolio.id)
    if not include_paper:
        stmt = stmt.where(Portfolio.kind == "tracked")
    ps = db.scalars(stmt).all()
    fx_needed = any(p.base_currency != currency or needs_fx(p, [to_tx(r) for r in p.transactions]) for p in ps)
    if fx_needed:
        ensure_prices(md, [FX_TICKER])
    rates = Rates(md, required=fx_needed)

    rows, errors, merged, by_ccy, by_type = [], [], {}, {}, {}
    hist_value, hist_net = [], []
    valued: list[tuple[Portfolio, list[dict], float]] = []
    totals = {k: 0.0 for k in ("totalValue", "investedValue", "cashValue", "netDeposits", "gain", "dayChange",
                               "unrealized", "realized", "dividends", "fees")}
    for p in ps:
        txs = [to_tx(r) for r in p.transactions]
        if not txs:
            continue
        try:
            led = engine.replay(txs, p.base_currency, rates.fx, paper=p.kind == "paper")
        except LedgerError as exc:
            errors.append({"id": p.id, "name": p.name, "error": str(exc)})
            continue
        last, prev, asof = latest_closes(db, list(led.positions))
        val = engine.value(led, last, prev, rates.now(p.base_currency), engine.shares(txs, before=asof) if asof else None)
        conv = rates.fx(p.base_currency, currency)
        s = val["summary"]
        for k in totals:
            totals[k] += s[k] * conv
        kind = p.account_type if p.kind == "tracked" else "paper"
        rows.append({"id": p.id, "name": p.name, "kind": p.kind, "baseCurrency": p.base_currency,
                     "accountType": kind, "accountLabel": "Paper" if kind == "paper" else accounts.label(kind),
                     "value": s["totalValue"] * conv, "gain": s["gain"] * conv, "dayChange": s["dayChange"] * conv,
                     "netDeposits": s["netDeposits"] * conv, "cash": s["cashValue"] * conv, "holdings": len(led.positions)})
        t = by_type.setdefault(kind, {"type": kind, "label": rows[-1]["accountLabel"], "value": 0.0, "portfolios": 0})
        t["value"] += s["totalValue"] * conv
        t["portfolios"] += 1
        for x in val["byCurrency"]:
            by_ccy[x["currency"]] = by_ccy.get(x["currency"], 0.0) + x["valueBase"] * conv
        for h in val["holdings"]:
            m = merged.setdefault(h["ticker"], {"ticker": h["ticker"], "currency": h["currency"], "quantity": 0.0,
                                                "price": h["price"], "value": 0.0, "cost": 0.0, "accounts": []})
            m["quantity"] += h["quantity"]
            m["value"] += (h["marketValueBase"] or 0.0) * conv
            m["cost"] += h["costBase"] * conv
            m["accounts"].append({"id": p.id, "name": p.name, "quantity": h["quantity"]})
        valued.append((p, val["holdings"], conv))
        hist = value_history(md, p, txs, rates)
        rows[-1]["weekChange"] = week_change(hist, today) * conv if not hist.empty else None
        if not hist.empty:
            hist_value.append(_in(hist["value"], rates.series, p.base_currency, currency))
            hist_net.append(_in(hist["netDeposits"], rates.series, p.base_currency, currency))

    total = totals["totalValue"]
    holdings = sorted(merged.values(), key=lambda m: -m["value"])
    for m in holdings:
        m["weight"] = m["value"] / total if total > 0 else None
        m["gain"] = m["value"] - m["cost"]
        m["gainPct"] = m["value"] / m["cost"] - 1 if m["cost"] > 0 else None
    history = []
    if hist_value:
        days = hist_value[0].index
        for s in hist_value[1:]:
            days = days.union(s.index)

        def add(parts: list[pd.Series]) -> pd.Series:
            out = pd.Series(0.0, index=days)
            for s in parts:
                out += s.reindex(s.index.union(days)).ffill().reindex(days).fillna(0.0)
            return out
        v, n = add(hist_value), add(hist_net)
        history = [{"date": d.strftime("%Y-%m-%d"), "value": round(float(v[d]), 2), "netDeposits": round(float(n[d]), 2)}
                   for d in days]
    totals["gainPct"] = total / totals["netDeposits"] - 1 if totals["netDeposits"] > 0 else None
    totals["weekChange"] = sum(r.get("weekChange") or 0.0 for r in rows)
    return {
        "currency": currency, "includePaper": include_paper,
        "fxRate": {"usdcad": rates.usdcad(), "asOf": rates.series.index[-1].date().isoformat()}
        if not rates.series.empty else None,
        "summary": totals,
        "portfolios": rows, "errors": errors,
        "byAccountType": sorted(({**t, "weight": t["value"] / total if total > 0 else None} for t in by_type.values()),
                                key=lambda t: -t["value"]),
        "byCurrency": [{"currency": c, "value": v, "weight": v / total if total > 0 else None}
                       for c, v in sorted(by_ccy.items())],
        "holdings": holdings,
        "history": history,
        "income": _income(valued, [p for p, _, _ in valued], rates, currency, md, today),
        "room": room(db, md, today),
    }

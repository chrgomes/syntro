"""
The earnings and dividend calendar for the stocks held in any portfolio and on the watchlist, and
reminders a few days before.

Earnings dates and the next ex-dividend and payment dates are the provider's (Yahoo's calendar,
from the company's announcements or its estimate). Funds have no earnings; their dividends, and any
stock's beyond the one announced, are projected from the dividend history's schedule
(income.schedule) and marked as expected. Amounts are per share in the listing's currency, and for
held stocks also for the shares held across portfolios.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import prefs
from ..marketdata import MarketDataError, MarketDataService
from ..models import Notification, Portfolio, WatchlistItem
from . import engine, income
from .engine import listing_currency

PREF_KEY = "calendar"
DEFAULTS = {"remindDays": 0, "remindWatchlist": False}     # 0: no reminders
MAX_REMIND_DAYS = 14
WORKERS = 6
SAME_DIVIDEND = 20          # a projected ex-date this close to the announced one is the same payment
LINK = "/admin/portfolios/calendar"

_reminded_on: dict[str, date] = {}       # last day reminders were made, this process


def universe(db: Session) -> dict[str, dict]:
    """ticker -> {held: [{id, name, kind, quantity}], quantity, watched}."""
    out: dict[str, dict] = {}
    for p in db.scalars(select(Portfolio).order_by(Portfolio.id)):
        txs = [engine.Tx(kind=r.kind, day=r.day, currency=r.currency, ticker=r.ticker, quantity=r.quantity,
                         price=r.price, amount=r.amount, fee=r.fee or 0.0, id=r.id) for r in p.transactions]
        for t, q in engine.shares(txs).items():
            e = out.setdefault(t, {"held": [], "quantity": 0.0, "watched": False})
            e["held"].append({"id": p.id, "name": p.name, "kind": p.kind, "quantity": q})
            e["quantity"] += q
    for w in db.scalars(select(WatchlistItem)):
        out.setdefault(w.ticker, {"held": [], "quantity": 0.0, "watched": False})["watched"] = True
    return out


def fetch(md: MarketDataService, tickers: list[str], today: date) -> tuple[dict, dict, list[dict]]:
    """Each ticker's calendar and dividend schedule, in parallel. Failures are listed, not raised."""
    def one(t: str):
        try:
            cal = md.calendar(t)
        except MarketDataError as exc:
            return t, None, None, str(exc)
        try:
            ev = md.actions(t)
            sched = income.schedule(ev["Dividends"] if not ev.empty else pd.Series(dtype=float), today)
        except MarketDataError:
            sched = None
        return t, cal, sched, None

    cals, scheds, failed = {}, {}, []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for t, cal, sched, err in pool.map(one, tickers):
            if err:
                failed.append({"ticker": t, "error": err})
            cals[t], scheds[t] = cal, sched
    return cals, scheds, failed


def build(entries: dict[str, dict], cals: dict[str, dict | None], scheds: dict[str, dict | None], today: date,
          days: int) -> list[dict]:
    """Events from today to `days` ahead, by day: earnings, ex-dividend dates (announced or expected)."""
    end = today + timedelta(days=days)
    out = []
    for t, e in entries.items():
        cal, s = cals.get(t) or {}, scheds.get(t)
        base = {"ticker": t, "currency": listing_currency(t), "held": e["held"], "quantity": e["quantity"],
                "watched": e["watched"]}
        for d in cal.get("earnings") or []:
            if today <= d <= end:
                out.append({**base, "kind": "earnings", "day": d.isoformat(), "expected": False,
                            "epsAverage": cal.get("epsAverage"), "epsLow": cal.get("epsLow"), "epsHigh": cal.get("epsHigh"),
                            "revenueAverage": cal.get("revenueAverage")})
        per_share = s["amount"] if s else None
        announced = cal.get("exDividend")
        if announced and today <= announced <= end:
            pay = cal.get("dividendDate")
            out.append({**base, "kind": "exDividend", "day": announced.isoformat(), "expected": False,
                        "payDay": pay.isoformat() if pay and pay >= announced else None, "perShare": per_share,
                        "frequency": s["label"] if s else None,
                        "amount": e["quantity"] * per_share if per_share and e["quantity"] else None})
        for d in (s["upcoming"] if s else []):
            if d > end or (announced and abs((d - announced).days) <= SAME_DIVIDEND):
                continue
            out.append({**base, "kind": "exDividend", "day": d.isoformat(), "expected": True, "payDay": None,
                        "perShare": per_share, "frequency": s["label"],
                        "amount": e["quantity"] * per_share if e["quantity"] else None})
    return sorted(out, key=lambda ev: (ev["day"], ev["kind"] != "earnings", ev["ticker"]))


def calendar(db: Session, md: MarketDataService, days: int = 60, today: date | None = None) -> dict:
    today = today or date.today()
    entries = universe(db)
    cals, scheds, failed = fetch(md, sorted(entries), today)
    events = build(entries, cals, scheds, today, days)
    tickers = []
    for t, e in sorted(entries.items()):
        nxt = {k: next((ev for ev in events if ev["ticker"] == t and ev["kind"] == k), None) for k in ("earnings", "exDividend")}
        tickers.append({"ticker": t, "held": e["held"], "watched": e["watched"],
                        "nextEarnings": nxt["earnings"]["day"] if nxt["earnings"] else None,
                        "nextExDividend": nxt["exDividend"]["day"] if nxt["exDividend"] else None,
                        "nextExDividendExpected": nxt["exDividend"]["expected"] if nxt["exDividend"] else None})
    return {"from": today.isoformat(), "to": (today + timedelta(days=days)).isoformat(), "days": days,
            "events": events, "tickers": tickers, "failed": failed, "settings": prefs.get(db, PREF_KEY, DEFAULTS),
            "source": md.provider.label}


def _title(ev: dict) -> str:
    d = date.fromisoformat(ev["day"])
    when = f"{d:%a %b} {d.day}"
    if ev["kind"] == "earnings":
        return f"{ev['ticker']} reports earnings {when}"
    return f"{ev['ticker']} goes ex-dividend {when}" + (" (expected)" if ev["expected"] else "")


def remind(db: Session, md: MarketDataService, today: date | None = None, *, force: bool = False) -> int:
    """
    Notifications for events within the chosen number of days, for held stocks (and watched ones,
    if chosen), each once. Runs at most once a day per process unless forced. Returns how many.
    """
    today = today or date.today()
    s = prefs.get(db, PREF_KEY, DEFAULTS)
    days = int(s.get("remindDays") or 0)
    if days <= 0 or (not force and _reminded_on.get("day") == today):
        return 0
    _reminded_on["day"] = today
    entries = {t: e for t, e in universe(db).items() if e["held"] or (s.get("remindWatchlist") and e["watched"])}
    if not entries:
        return 0
    cals, scheds, _ = fetch(md, sorted(entries), today)
    made = 0
    for ev in build(entries, cals, scheds, today, days):
        title = _title(ev)
        if db.scalar(select(Notification.id).where(Notification.kind == "calendar", Notification.title == title)):
            continue
        if ev["kind"] == "earnings":
            body = f"Analysts expect EPS of {ev['epsAverage']:.2f}." if ev.get("epsAverage") is not None else ""
        else:
            body = (f"{ev['perShare']:.4g} {ev['currency']} a share" if ev.get("perShare") else "") + \
                   (f", about {ev['amount']:,.2f} {ev['currency']} on the shares held" if ev.get("amount") else "") + \
                   (f"; paid {ev['payDay']}" if ev.get("payDay") else "")
        if ev["held"]:
            body = (body + " " if body else "") + "Held in " + ", ".join(h["name"] for h in ev["held"]) + "."
        db.add(Notification(kind="calendar", title=title[:200], body=body[:600], link=LINK))
        made += 1
    db.commit()
    return made

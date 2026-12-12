"""One check of every open paper order and active price alert, at live prices."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, digest
from ..mailer import send_alert_email
from ..marketdata import MarketDataError, MarketDataService
from ..models import Notification, PaperOrder, Portfolio, PriceAlert, now
from ..portfolio import events as calendar_events, service as portfolio_service
from ..portfolio.engine import LedgerError, listing_currency
from . import rules

log = logging.getLogger("syntro.alerts")
WORKERS = 4
_lock = threading.Lock()         # one check at a time (the scheduler and "Check now" can overlap)


def fmt_price(value: float, ticker: str) -> str:
    return f"{'US$' if listing_currency(ticker) == 'USD' else '$'}{value:,.2f}"


def notify(db: Session, kind: str, title: str, body: str = "", link: str = "") -> Notification:
    n = Notification(kind=kind, title=title[:200], body=body[:600], link=link[:200])
    db.add(n)
    return n


def quotes(md: MarketDataService, tickers: list[str]) -> tuple[dict[str, dict], dict[str, str]]:
    def fetch(t: str):
        try:
            return t, md.quote(t), None
        except MarketDataError as exc:
            return t, None, str(exc)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(fetch, sorted(set(tickers))))
    return {t: q for t, q, _ in results if q}, {t: e for t, _, e in results if e}


def fill(db: Session, md: MarketDataService, order: PaperOrder, price: float) -> None:
    """Fills an order at `price` as an ordinary paper trade, or rejects it if the ledger won't take it."""
    p = db.get(Portfolio, order.portfolio_id)
    label = f"{order.type} {order.side} of {order.quantity:g} {order.ticker}"
    try:
        row, _ = portfolio_service.paper_trade(
            db, md, p, order.side, order.ticker, order.quantity, price,
            f"{order.type.capitalize()} order #{order.id} ({order.type} {fmt_price(order.price, order.ticker)})")
    except (LedgerError, MarketDataError) as exc:
        order.status, order.message, order.closed_at = "rejected", str(exc)[:300], now()
        notify(db, "order", f"Order rejected: {label} in {p.name}", str(exc), f"/admin/portfolios/{p.id}")
        db.commit()
        return
    order.status, order.fill_price, order.transaction_id, order.closed_at = "filled", price, row.id, now()
    if order.journal:
        _journal(db, md, row, order)
    verb = "Bought" if order.side == "buy" else "Sold"
    notify(db, "order", f"{verb} {order.quantity:g} {order.ticker} at {fmt_price(price, order.ticker)} in {p.name}",
           f"{order.type.capitalize()} order at {fmt_price(order.price, order.ticker)} filled.", f"/admin/portfolios/{p.id}")
    db.commit()


def check_orders(db: Session, md: MarketDataService, orders: list[PaperOrder], live: dict[str, dict], today: date) -> dict:
    filled = rejected = expired = 0
    for o in orders:
        if o.expires_on and o.expires_on < today:
            o.status, o.closed_at = "expired", now()
            p = db.get(Portfolio, o.portfolio_id)
            notify(db, "order", f"Order expired: {o.type} {o.side} of {o.quantity:g} {o.ticker} in {p.name}",
                   f"Its {o.type} price of {fmt_price(o.price, o.ticker)} wasn't reached by {o.expires_on:%b} {o.expires_on.day}.",
                   f"/admin/portfolios/{p.id}")
            db.commit()
            expired += 1
            continue
        q = live.get(o.ticker)
        if not q:
            continue
        o.last_price, o.checked_at = q["price"], now()
        if rules.order_triggered(o.side, o.type, o.price, q["price"]):
            fill(db, md, o, q["price"])
            filled += o.status == "filled"
            rejected += o.status == "rejected"
        else:
            db.commit()
    return {"filled": filled, "rejected": rejected, "expired": expired}


def check_alerts(db: Session, alerts: list[PriceAlert], live: dict[str, dict], today: date) -> int:
    fired = 0
    for a in alerts:
        q = live.get(a.ticker)
        if not q:
            continue
        price, change = q.get("price"), q.get("changePct")
        a.last_price, a.last_change, a.checked_at = price, change, now()
        fires, a.armed = rules.alert_check(a.kind, a.threshold, a.armed, price, change, a.triggered_on, today)
        if fires:
            fired += 1
            a.triggered_at, a.triggered_on, a.times_triggered = now(), today, a.times_triggered + 1
            if not a.repeat:
                a.active = False
            if a.kind == "move":
                title = f"{a.ticker} {'up' if change >= 0 else 'down'} {abs(change) * 100:.1f}% today, at {fmt_price(price, a.ticker)}"
                level = f"Your alert: a move of {a.threshold:g}% or more."
            else:
                title = f"{a.ticker} is {'above' if a.kind == 'above' else 'below'} {fmt_price(a.threshold, a.ticker)}: {fmt_price(price, a.ticker)}"
                level = f"Today {change * 100:+.1f}%." if change is not None else ""
            body = " ".join(x for x in (level, a.note, "" if a.repeat else "This one-time alert is now off.") if x)
            notify(db, "alert", title, body, f"/admin/market/stock/{a.ticker}")
        db.commit()
    return fired


def run(db: Session, md: MarketDataService) -> dict:
    """One check. Returns counts, quote failures, and how many notifications were emailed."""
    with _lock:
        today = date.today()
        orders = list(db.scalars(select(PaperOrder).where(PaperOrder.status == "open").order_by(PaperOrder.id)))
        alerts = list(db.scalars(select(PriceAlert).where(PriceAlert.active.is_(True)).order_by(PriceAlert.id)))
        before = db.scalar(select(Notification.id).order_by(Notification.id.desc()).limit(1)) or 0
        live, failed = quotes(md, [o.ticker for o in orders] + [a.ticker for a in alerts]) if orders or alerts else ({}, {})
        result = check_orders(db, md, orders, live, today)
        result["fired"] = check_alerts(db, alerts, live, today)
        try:
            result["reminders"] = calendar_events.remind(db, md, today)
        except Exception:  # noqa: BLE001  reminders mustn't stop orders and alerts
            log.exception("Calendar reminders failed")
            db.rollback()
            result["reminders"] = 0
        new = list(db.scalars(select(Notification).where(Notification.id > before, Notification.emailed.is_(False))
                              .order_by(Notification.id)))
        emailed = 0
        if new and send_alert_email([{"title": n.title, "body": n.body} for n in new]):
            for n in new:
                n.emailed = True
            db.commit()
            emailed = len(new)
        try:
            result["digest"] = digest.maybe_send(db, md)
        except Exception:  # noqa: BLE001  the digest mustn't stop orders and alerts
            log.exception("Weekly digest failed")
            db.rollback()
            result["digest"] = False
        try:
            audit.prune(db)
        except Exception:  # noqa: BLE001  housekeeping mustn't stop orders and alerts
            log.exception("Pruning the audit log failed")
            db.rollback()
        result.update(orders=len(orders), alerts=len(alerts), notifications=len(new), emailed=emailed,
                      failed=[{"ticker": t, "error": e} for t, e in failed.items()], at=now().isoformat(timespec="seconds"))
        return result


def check_new_order(db: Session, md: MarketDataService, order: PaperOrder) -> None:
    """Checks a just-placed order at once, so one whose price is already met fills now."""
    with _lock:
        try:
            q = md.quote(order.ticker)
        except MarketDataError:
            return
        check_orders(db, md, [order], {order.ticker: q}, date.today())


def _journal(db: Session, md, row, order: PaperOrder) -> None:
    """Saves the order's journal note on its trade. A stop or target the fill price went past is
    left out, and the note says so."""
    note = dict(order.journal)
    try:
        portfolio_service.save_note(db, md, row, note)
    except LedgerError as exc:              # raised before anything changes
        dropped = f"(Stop and target left out at the fill: {exc})"
        note.update(stop=None, target=None, reason=f"{note.get('reason') or ''} {dropped}".strip())
        portfolio_service.save_note(db, md, row, note)

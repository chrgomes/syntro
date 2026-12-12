"""
The weekly digest: one email on the chosen weekday and hour (the server's local time) with the
week's portfolio performance, the biggest movers among the holdings, notable opportunity-score
changes, the alerts and orders of the week, trade-journal reminders, the earnings and ex-dividend
dates coming up, and any contribution room exceeded. Sent by the background checker; can also be
previewed and sent from the admin.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import prefs
from .config import settings
from .mailer import digest_configured, send_digest
from .marketdata import MarketDataService
from .models import Notification, PriceBar, ScoreSnapshot, WatchlistItem
from .portfolio import events, planning, service
from .portfolio.engine import LedgerError

PREF_KEY = "digest"
DEFAULTS = {"enabled": False, "weekday": 0, "hour": 7, "to": "", "lastSent": None}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SCORE_MOVE = 10              # points: a score change this big is notable
LESSON_DAYS = 30             # closed trades this recent without a lesson are listed
MOVERS = 3

NAVY, SKY, PINK, INK, SOFT, LINE, UP, DOWN = "#0a2540", "#8fd3ff", "#ff5c8a", "#1a2b3c", "#5b6b7c", "#e3e8ee", "#0d7a4a", "#c4153f"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


def recipients(s: dict) -> list[str]:
    own = [x.strip() for x in (s.get("to") or "").split(",") if x.strip()]
    return own or list(settings.alert_notify_to) or list(settings.notify_to) or ([settings.admin_email] if settings.admin_email else [])


def _week_return(db: Session, ticker: str, today: date) -> float | None:
    rows = db.execute(select(PriceBar.day, PriceBar.close).where(PriceBar.ticker == ticker,
                                                                PriceBar.day >= today - timedelta(days=16))
                      .order_by(PriceBar.day)).all()
    if len(rows) < 2:
        return None
    cut = rows[-1][0] - timedelta(days=7)
    then = [c for d, c in rows if d <= cut]
    return float(rows[-1][1]) / float(then[-1]) - 1 if then else None


def _scores(db: Session, tickers: list[str]) -> list[dict]:
    out = []
    for t in tickers:
        snaps = db.scalars(select(ScoreSnapshot).where(ScoreSnapshot.ticker == t).order_by(ScoreSnapshot.day.desc())
                           .limit(15)).all()
        if len(snaps) < 2:
            continue
        now = snaps[0]
        then = next((s for s in snaps[1:] if s.day <= now.day - timedelta(days=7)), None)
        if then and abs(now.score - then.score) >= SCORE_MOVE:
            out.append({"ticker": t, "from": then.score, "to": now.score, "change": now.score - then.score})
    return sorted(out, key=lambda r: -abs(r["change"]))


def build(db: Session, md: MarketDataService, today: date | None = None) -> dict:
    today = today or date.today()
    ov = planning.overview(db, md, "CAD", False, today)
    movers = []
    for h in ov["holdings"]:
        r = _week_return(db, h["ticker"], today)
        if r is not None:
            movers.append({"ticker": h["ticker"], "return": r, "value": h["value"]})
    movers.sort(key=lambda m: -m["return"])
    watched = [w.ticker for w in db.scalars(select(WatchlistItem))]
    since = datetime.combine(today - timedelta(days=7), datetime.min.time())
    notes = db.scalars(select(Notification).where(Notification.created_at >= since, Notification.kind.in_(("alert", "order")))
                       .order_by(Notification.created_at.desc())).all()
    lessons, no_stop = [], []
    try:
        j = service.journal(db, md)
        for t in j["trades"]:
            if not t["open"] and t["closed"] and date.fromisoformat(t["closed"]) >= today - timedelta(days=LESSON_DAYS) \
                    and not (t.get("lesson") or "").strip():
                lessons.append({"ticker": t["ticker"], "portfolio": t["portfolio"], "closed": t["closed"], "gain": t["gainCad"]})
            elif t["open"] and t.get("stop") is None:
                no_stop.append({"ticker": t["ticker"], "portfolio": t["portfolio"], "opened": t["opened"]})
    except LedgerError:
        pass
    cal = events.calendar(db, md, days=7, today=today)
    coming = [e for e in cal["events"] if e["held"]]
    held_tickers = [h["ticker"] for h in ov["holdings"]]
    return {
        "date": today.isoformat(), "currency": "CAD",
        "summary": ov["summary"], "portfolios": ov["portfolios"],
        "best": [m for m in movers if m["return"] > 0][:MOVERS],
        "worst": [m for m in reversed(movers) if m["return"] < 0][:MOVERS],
        "scores": _scores(db, list(dict.fromkeys(held_tickers + watched))),
        "notifications": [{"title": n.title, "body": n.body, "at": n.created_at.isoformat() + "Z"} for n in notes],
        "lessons": lessons, "noStop": no_stop,
        "coming": coming, "watchedComing": [e for e in cal["events"] if not e["held"]],
        "room": [r for r in ov["room"] if r.get("over", 0) > 0.005],
        "income": {"annual": ov["income"]["annual"], "nextMonth": ov["income"]["months"][1]["gross"] if len(ov["income"]["months"]) > 1 else 0.0},
    }


# ---------- rendering ----------
def _money(v: float | None, signed: bool = False) -> str:
    if v is None:
        return "–"
    s = f"${abs(v):,.2f}"
    return ("+" if v > 0 and signed else "-" if v < 0 else "") + s


def _pct(v: float | None, signed: bool = True) -> str:
    if v is None:
        return "–"
    return f"{'+' if signed and v > 0 else ''}{v * 100:.1f}%"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d:%a %b} {d.day}"


def _event_text(e: dict) -> str:
    if e["kind"] == "earnings":
        eps = f" (EPS estimate {e['epsAverage']:.2f})" if e.get("epsAverage") is not None else ""
        return f"{_day(e['day'])}: {e['ticker']} reports earnings{eps}"
    amt = f", about {e['amount']:,.2f} {e['currency']} on your shares" if e.get("amount") else ""
    return f"{_day(e['day'])}: {e['ticker']} goes ex-dividend{' (expected)' if e['expected'] else ''}{amt}"


def sections(d: dict) -> list[tuple[str, list[str]]]:
    """(heading, lines) in plain text, shared by the text and HTML versions."""
    s = d["summary"]
    out = []
    lines = [f"All together: {_money(s.get('weekChange'), True)} this week, {_money(s['gain'], True)} overall "
             f"on {_money(s['netDeposits'])} put in."]
    for p in d["portfolios"]:
        lines.append(f"{p['name']} ({p['accountLabel']}): {_money(p['value'])}, {_money(p.get('weekChange'), True)} this week")
    out.append(("Portfolios", lines))
    if d["best"] or d["worst"]:
        movers = [("Up most", d["best"]), ("Down most", d["worst"])]
        out.append(("Movers this week", [f"{label}: " + ", ".join(f"{m['ticker']} {_pct(m['return'])}" for m in ms)
                                         for label, ms in movers if ms]))
    if d["coming"] or d["watchedComing"]:
        out.append(("Coming up", [_event_text(e) for e in d["coming"]]
                    + [_event_text(e) + " (watchlist)" for e in d["watchedComing"]]))
    if d["scores"]:
        out.append(("Score changes", [f"{x['ticker']}: {x['from']:.0f} to {x['to']:.0f} ({x['change']:+.0f})" for x in d["scores"]]))
    if d["notifications"]:
        out.append(("Alerts and orders this week", [x["title"] for x in d["notifications"]]))
    if d["lessons"] or d["noStop"]:
        out.append(("Trade journal", [f"Add a lesson: {x['ticker']} in {x['portfolio']}, closed {_day(x['closed'])} "
                                      f"({_money(x['gain'], True)})" for x in d["lessons"]]
                    + [f"No stop set: {x['ticker']} in {x['portfolio']}, opened {_day(x['opened'])}" for x in d["noStop"]]))
    if d["room"]:
        out.append(("Contribution room", [f"{r['label']} is over its room by {_money(r['over'])}." for r in d["room"]]))
    out.append(("Dividends", [f"About {_money(d['income']['annual'])} expected over the next 12 months, "
                              f"{_money(d['income']['nextMonth'])} next month."]))
    return out


def render(d: dict) -> tuple[str, str, str]:
    s = d["summary"]
    day = date.fromisoformat(d["date"])
    subject = f"SYNTRO weekly: {_money(s.get('weekChange'), True)} this week, {_money(s['totalValue'])} in all"
    secs = sections(d)
    text = f"SYNTRO weekly digest, {day:%B} {day.day}, {day.year}\n(amounts in CAD)\n\n" + "\n\n".join(
        h + "\n" + "\n".join(f"- {line}" for line in lines) for h, lines in secs) + \
        "\n\nResearch tool only, not investment advice. Change or stop this email in the admin under Alerts > Weekly digest.\n"
    wk = s.get("weekChange") or 0.0
    color = UP if wk > 0 else DOWN if wk < 0 else INK
    blocks = []
    for h, lines in secs:
        items = "".join(f'<li style="margin:0 0 6px;">{html.escape(x)}</li>' for x in lines)
        blocks.append(f'<h2 style="font-size:16px;margin:24px 0 8px;color:{NAVY};">{html.escape(h)}</h2>'
                      f'<ul style="margin:0;padding-left:18px;color:{INK};font-size:14px;line-height:1.5;">{items}</ul>')
    body = f"""<!DOCTYPE html><html><body style="margin:0;background:#f4f7fa;font-family:{FONT};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f7fa;"><tr><td align="center" style="padding:24px 12px;">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:12px;overflow:hidden;">
<tr><td style="background:{NAVY};padding:20px 24px;color:#ffffff;">
<div style="font-size:13px;letter-spacing:.08em;color:{SKY};font-weight:600;">SYNTRO WEEKLY</div>
<div style="font-size:14px;margin-top:4px;color:#cfe3f3;">{day:%A, %B} {day.day}, {day.year} · amounts in CAD</div></td></tr>
<tr><td style="padding:20px 24px 4px;border-bottom:1px solid {LINE};">
<div style="font-size:13px;color:{SOFT};">Net worth</div>
<div style="font-size:28px;font-weight:600;color:{NAVY};">{_money(s['totalValue'])}</div>
<div style="font-size:15px;color:{color};font-weight:600;margin:2px 0 14px;">{_money(wk, True)} this week</div></td></tr>
<tr><td style="padding:0 24px 24px;">{''.join(blocks)}
<p style="margin:28px 0 0;padding-top:12px;border-top:3px solid {PINK};font-size:12px;color:{SOFT};">Research tool only, not investment advice.
Change or stop this email in the admin under Alerts, Weekly digest.</p></td></tr></table></td></tr></table></body></html>"""
    return subject, text, body


# ---------- sending ----------
def settings_out(db: Session) -> dict:
    s = prefs.get(db, PREF_KEY, DEFAULTS)
    return {**s, "recipients": recipients(s), "mailConfigured": digest_configured(), "weekdays": list(WEEKDAYS)}


def send(db: Session, md: MarketDataService, today: date | None = None) -> dict:
    s = prefs.get(db, PREF_KEY, DEFAULTS)
    to = recipients(s)
    if not digest_configured():
        return {"sent": False, "to": to, "error": "Email isn't set up: set SMTP_HOST and MAIL_FROM in backend/.env."}
    if not to:
        return {"sent": False, "to": to, "error": "No recipient: enter an address."}
    subject, text, body = render(build(db, md, today))
    ok = send_digest(subject, text, body, to)
    if ok:
        prefs.put(db, PREF_KEY, {**s, "lastSent": (today or date.today()).isoformat()})
    return {"sent": ok, "to": to, "subject": subject, "error": None if ok else "The mail server refused it: see the API log."}


def due(s: dict, now: datetime) -> bool:
    return bool(s.get("enabled")) and now.weekday() == int(s.get("weekday", 0)) and now.hour >= int(s.get("hour", 7)) \
        and s.get("lastSent") != now.date().isoformat()


def maybe_send(db: Session, md: MarketDataService, now: datetime | None = None) -> bool:
    """Sends the digest when it's due (the chosen weekday, from the chosen hour, once that day)."""
    now = now or datetime.now()
    s = prefs.get(db, PREF_KEY, DEFAULTS)
    if not due(s, now):
        return False
    return send(db, md, now.date())["sent"]

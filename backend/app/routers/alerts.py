"""
Price alerts, notifications and the background checker. Admin sign-in required.

  GET    /api/admin/alerts                    alerts, newest first
  POST   /api/admin/alerts                    create (above / below a price, or a day's move of N%)
  PATCH  /api/admin/alerts/{id}               switch on or off (re-arms), change threshold, repeat or note
  DELETE /api/admin/alerts/{id}               delete
  POST   /api/admin/alerts/check              check every open order and active alert now
  GET    /api/admin/alerts/status             the background checker: on or off, interval, last run
  GET    /api/admin/notifications             recent notifications and the unread count
  POST   /api/admin/notifications/read        mark all (or the given ids) read
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..alerts import scheduler
from ..db import get_db
from ..mailer import alert_mail_configured
from ..marketdata import MarketDataError, market_data, validate_ticker
from ..models import Notification, PriceAlert, now
from ..security import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin: alerts"], dependencies=[Depends(require_admin)])
MAX_ALERTS = 200


class AlertIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=15)
    kind: Literal["above", "below", "move"]
    threshold: float = Field(gt=0, le=1e7)
    repeat: bool = False
    note: str = Field(default="", max_length=300)


class AlertPatch(BaseModel):
    active: bool | None = None
    threshold: float | None = Field(default=None, gt=0, le=1e7)
    repeat: bool | None = None
    note: str | None = Field(default=None, max_length=300)


class ReadIn(BaseModel):
    ids: list[int] | None = None


def _out(a: PriceAlert) -> dict:
    return {"id": a.id, "ticker": a.ticker, "kind": a.kind, "threshold": a.threshold, "repeat": a.repeat,
            "active": a.active, "armed": a.armed, "note": a.note, "createdAt": a.created_at,
            "triggeredAt": a.triggered_at, "timesTriggered": a.times_triggered, "lastPrice": a.last_price,
            "lastChange": a.last_change, "checkedAt": a.checked_at}


def _get(db: Session, aid: int) -> PriceAlert:
    a = db.get(PriceAlert, aid)
    if not a:
        raise HTTPException(404, "Alert not found")
    return a


def _check_threshold(kind: str, threshold: float) -> None:
    if kind == "move" and threshold > 100:
        raise HTTPException(422, "A day's move is a percentage: enter up to 100.")


@router.get("/alerts")
def list_alerts(db: Session = Depends(get_db)):
    return [_out(a) for a in db.scalars(select(PriceAlert).order_by(PriceAlert.active.desc(), PriceAlert.created_at.desc(),
                                                                    PriceAlert.id.desc()))]


@router.post("/alerts", status_code=status.HTTP_201_CREATED)
def create_alert(body: AlertIn, db: Session = Depends(get_db)):
    _check_threshold(body.kind, body.threshold)
    if (db.scalar(select(func.count()).select_from(PriceAlert)) or 0) >= MAX_ALERTS:
        raise HTTPException(409, f"That's {MAX_ALERTS} alerts already: delete some first.")
    md = market_data(db)
    try:
        ticker = validate_ticker(body.ticker)
        q = md.quote(ticker)
    except MarketDataError as exc:
        raise HTTPException(422, str(exc)) from exc
    a = PriceAlert(ticker=ticker, kind=body.kind, threshold=body.threshold, repeat=body.repeat, note=body.note.strip(),
                   last_price=q["price"], last_change=q.get("changePct"), checked_at=now())
    # Already past the level: wait until it comes back before firing, rather than firing at once
    if body.kind == "above" and q["price"] >= body.threshold or body.kind == "below" and q["price"] <= body.threshold:
        a.armed = False
    db.add(a)
    db.commit()
    db.refresh(a)
    return _out(a)


@router.patch("/alerts/{aid}")
def edit_alert(aid: int, body: AlertPatch, db: Session = Depends(get_db)):
    a = _get(db, aid)
    if body.threshold is not None:
        _check_threshold(a.kind, body.threshold)
        a.threshold, a.armed = body.threshold, True
    if body.active is not None:
        a.active = body.active
        if body.active:
            a.armed = True
    if body.repeat is not None:
        a.repeat = body.repeat
    if body.note is not None:
        a.note = body.note.strip()
    db.commit()
    return _out(a)


@router.delete("/alerts/{aid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_alert(aid: int, db: Session = Depends(get_db)):
    db.delete(_get(db, aid))
    db.commit()


@router.post("/alerts/check")
def check_now():
    """Checks orders and alerts now, as the background checker would."""
    return scheduler.run_once()


@router.get("/alerts/status")
def checker_status():
    return {**scheduler.status(), "email": alert_mail_configured()}


@router.get("/notifications")
def notifications(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).order_by(Notification.id.desc()).limit(limit))
    unread = db.scalar(select(func.count()).select_from(Notification).where(Notification.read_at.is_(None))) or 0
    return {"unread": unread, "items": [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
                                         "createdAt": n.created_at, "read": n.read_at is not None} for n in rows]}


@router.post("/notifications/read")
def mark_read(body: ReadIn, db: Session = Depends(get_db)):
    stmt = update(Notification).where(Notification.read_at.is_(None))
    if body.ids is not None:
        stmt = stmt.where(Notification.id.in_(body.ids))
    db.execute(stmt.values(read_at=now()))
    db.commit()
    return {"unread": db.scalar(select(func.count()).select_from(Notification).where(Notification.read_at.is_(None))) or 0}

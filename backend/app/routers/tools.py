"""
The earnings and dividend calendar, the stock screener and the weekly digest. Admin only.

  GET    /api/admin/calendar?days=60              earnings and ex-dividend dates for held and watched tickers
  GET    /api/admin/calendar/settings             reminder settings
  PUT    /api/admin/calendar/settings             {remindDays, remindWatchlist}
  GET    /api/admin/market/screener               every tracked ticker with returns, risk, technicals and score
  POST   /api/admin/market/screener/saved         save a screen {name, filters, sort, desc}
  DELETE /api/admin/market/screener/saved/{id}    forget it
  GET    /api/admin/digest/settings               weekly digest settings
  PUT    /api/admin/digest/settings               {enabled, weekday, hour, to}
  GET    /api/admin/digest/preview                the digest as it would go out (HTML)
  POST   /api/admin/digest/send                   send it now
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import digest, prefs
from ..db import get_db
from ..marketdata import MarketDataError, market_data
from ..models import SavedScreen
from ..portfolio import events
from ..portfolio.engine import LedgerError
from ..research import screener
from ..security import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin: tools"], dependencies=[Depends(require_admin)])


class CalendarSettings(BaseModel):
    remindDays: int = Field(ge=0, le=14)                 # 0: no reminders
    remindWatchlist: bool = False


class ScreenIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    filters: dict[str, float | bool | str | None] = Field(default_factory=dict)
    sort: str | None = Field(default=None, max_length=20)
    desc: bool = True


class DigestSettings(BaseModel):
    enabled: bool
    weekday: int = Field(ge=0, le=6)                     # 0 = Monday
    hour: int = Field(ge=0, le=23)
    to: str = Field(default="", max_length=500)          # comma-separated; empty: the alert recipients


@router.get("/calendar")
def get_calendar(days: int = Query(60, ge=7, le=180), db: Session = Depends(get_db)):
    try:
        return events.calendar(db, market_data(db), days)
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/calendar/settings")
def get_calendar_settings(db: Session = Depends(get_db)):
    return prefs.get(db, events.PREF_KEY, events.DEFAULTS)


@router.put("/calendar/settings")
def put_calendar_settings(body: CalendarSettings, db: Session = Depends(get_db)):
    return prefs.put(db, events.PREF_KEY, body.model_dump())


@router.get("/market/screener")
def get_screener(db: Session = Depends(get_db)):
    held = {t: [{"id": h["id"], "name": h["name"]} for h in e["held"]] for t, e in events.universe(db).items() if e["held"]}
    return screener.build(db, held)


@router.post("/market/screener/saved", status_code=status.HTTP_201_CREATED)
def save_screen(body: ScreenIn, db: Session = Depends(get_db)):
    name = body.name.strip()
    s = db.scalar(select(SavedScreen).where(SavedScreen.name == name))
    data = {"filters": {k: v for k, v in body.filters.items() if v is not None}, "sort": body.sort, "desc": body.desc}
    if s:
        s.filters = data                                 # same name: replace it
    else:
        s = SavedScreen(name=name, filters=data)
        db.add(s)
    db.commit()
    db.refresh(s)
    return screener.screen_out(s)


@router.delete("/market/screener/saved/{sid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_screen(sid: int, db: Session = Depends(get_db)):
    s = db.get(SavedScreen, sid)
    if not s:
        raise HTTPException(404, "Saved screen not found")
    db.delete(s)
    db.commit()


@router.get("/digest/settings")
def get_digest_settings(db: Session = Depends(get_db)):
    return digest.settings_out(db)


@router.put("/digest/settings")
def put_digest_settings(body: DigestSettings, db: Session = Depends(get_db)):
    to = [x.strip() for x in body.to.split(",") if x.strip()]
    bad = [x for x in to if "@" not in x or " " in x]
    if bad:
        raise HTTPException(422, f"Not an email address: {bad[0]}")
    old = prefs.get(db, digest.PREF_KEY, digest.DEFAULTS)
    prefs.put(db, digest.PREF_KEY, {**body.model_dump(), "to": ", ".join(to), "lastSent": old.get("lastSent")})
    return digest.settings_out(db)


@router.get("/digest/preview", response_class=HTMLResponse)
def preview_digest(db: Session = Depends(get_db)):
    try:
        _, _, body = digest.render(digest.build(db, market_data(db)))
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return HTMLResponse(body)


@router.post("/digest/send")
def send_digest(db: Session = Depends(get_db)):
    try:
        out = digest.send(db, market_data(db))
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if not out["sent"]:
        raise HTTPException(422, out["error"])
    return out

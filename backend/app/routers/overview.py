"""
Every portfolio together, and contribution room by account type. Admin only.

  GET    /api/admin/overview?currency=CAD&include_paper=false   value, history, holdings, income, room
  GET    /api/admin/contribution-room                           room for TFSA, RRSP and FHSA
  PUT    /api/admin/contribution-room/{type}                    the CRA's figure and the day it applies from
  DELETE /api/admin/contribution-room/{type}                    forget it
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..marketdata import market_data
from ..models import ContributionRoom
from ..portfolio import planning
from ..portfolio.engine import LedgerError
from ..security import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin: portfolios"], dependencies=[Depends(require_admin)])

RoomType = Literal["tfsa", "rrsp", "fhsa"]


class RoomIn(BaseModel):
    amount: float = Field(ge=-1e7, le=1e7)            # below zero: over-contributed on that day
    as_of: date
    lifetime: float | None = Field(default=None, ge=0, le=40000)   # FHSA: contributed before as_of


@router.get("/overview")
def get_overview(currency: Literal["CAD", "USD"] = "CAD", include_paper: bool = False, db: Session = Depends(get_db)):
    try:
        return planning.overview(db, market_data(db), currency, include_paper)
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/contribution-room")
def get_room(db: Session = Depends(get_db)):
    return planning.room(db, market_data(db))


@router.put("/contribution-room/{kind}")
def put_room(kind: RoomType, body: RoomIn, db: Session = Depends(get_db)):
    try:
        planning.save_room(db, kind, body.amount, body.as_of, body.lifetime)
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc
    return planning.room(db, market_data(db))


@router.delete("/contribution-room/{kind}", status_code=status.HTTP_200_OK)
def delete_room(kind: RoomType, db: Session = Depends(get_db)):
    rec = db.get(ContributionRoom, kind)
    if rec:
        db.delete(rec)
        db.commit()
    return planning.room(db, market_data(db))

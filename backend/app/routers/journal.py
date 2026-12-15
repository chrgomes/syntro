"""
The trade journal across portfolios. Admin sign-in required.

  GET /api/admin/journal?portfolio_id=      trades with notes and results, and statistics
  GET /api/admin/journal/export.csv?portfolio_id=
"""
from __future__ import annotations

import io

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..marketdata import market_data
from ..portfolio import service
from ..security import require_admin
from ..utils import SafeCsvWriter

router = APIRouter(prefix="/api/admin/journal", tags=["admin: journal"], dependencies=[Depends(require_admin)])


@router.get("")
def journal(portfolio_id: int | None = Query(default=None), db: Session = Depends(get_db)):
    return service.journal(db, market_data(db), portfolio_id)


def _num(v, fmt: str = "{:.2f}") -> str:
    return "" if v is None else fmt.format(v)


@router.get("/export.csv")
def export(portfolio_id: int | None = Query(default=None), db: Session = Depends(get_db)):
    data = service.journal(db, market_data(db), portfolio_id)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["Portfolio", "Stock", "Opened", "Closed", "Days", "Setup", "Confidence", "Entry price", "Shares",
                "Cost", "Gain", "Currency", "Return %", "Risk", "R", "Plan", "Score at entry", "Forecast at entry",
                "Reason", "Lesson"])
    for t in data["trades"]:
        snap = t["snapshot"] or {}
        first = next((e["note"] for e in t["entries"] if e["note"]), None) or {}
        w.writerow([t["portfolio"], t["ticker"], t["opened"], t["closed"] or "", t["days"], t["setup"],
                    t["confidence"] or "", _num(t["entryPrice"], "{:.4f}"), f"{t['shares']:g}", _num(t["cost"]),
                    _num(t["gain"]), t["baseCurrency"], _num(t["returnPct"] * 100 if t["returnPct"] is not None else None),
                    _num(t["risk"]), _num(t["r"]), t["planLabel"], _num(snap.get("score"), "{:.0f}"),
                    (snap.get("forecast") or {}).get("direction", ""), first.get("reason", ""), t["lesson"]])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="trade-journal.csv"'})

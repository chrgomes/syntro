"""
Capital gains report for Canadian taxes, across the tracked portfolios marked taxable. Admin only.

  GET /api/admin/tax-report?year=          dispositions with pooled ACB in CAD, totals, dividends
  GET /api/admin/tax-report/export.csv?year=  the dispositions as CSV
"""
from __future__ import annotations

import io
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..marketdata import market_data
from ..models import Portfolio
from ..portfolio import service, tax
from ..portfolio.engine import LedgerError
from ..security import require_admin
from ..utils import SafeCsvWriter

router = APIRouter(prefix="/api/admin/tax-report", tags=["admin: portfolios"], dependencies=[Depends(require_admin)])


def _report(db: Session, year: int) -> dict:
    portfolios = db.scalars(select(Portfolio).where(Portfolio.kind == "tracked").order_by(Portfolio.id)).all()
    entries = [tax.Entry(service.to_tx(r), p.id, p.name, p.taxable) for p in portfolios for r in p.transactions]
    md = market_data(db)
    usd = [e.tx.day for e in entries if e.taxable and e.tx.currency == "USD"]
    try:
        if usd:
            service.ensure_prices(md, [service.FX_TICKER])
            service.ensure_fx_since(md, min(usd))
        rates = service.Rates(md, required=bool(usd))
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc
    out = tax.report(entries, year, lambda currency, day: rates.fx(currency, "CAD", day))
    out["portfolios"] = [{"id": p.id, "name": p.name, "taxable": p.taxable, "entries": len(p.transactions)}
                         for p in portfolios]
    return out


@router.get("")
def report(year: int = Query(default_factory=lambda: date.today().year, ge=1990, le=2100),
           db: Session = Depends(get_db)):
    return _report(db, year)


@router.get("/export.csv")
def export(year: int = Query(ge=1990, le=2100), db: Session = Depends(get_db)):
    r = _report(db, year)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["Date sold", "Stock", "Shares", "Currency", "Price", "USD/CAD", "Proceeds (CAD)",
                "Outlays and expenses (CAD)", "Adjusted cost base (CAD)", "Gain or loss (CAD)",
                "Superficial loss denied (CAD)", "Gain or loss to report (CAD)", "Portfolio"])
    for s in r["sales"]:
        w.writerow([s["day"], s["ticker"], f"{s['quantity']:g}", s["currency"], f"{s['price']:.4f}",
                    f"{s['rate']:.4f}" if s["currency"] == "USD" else "", f"{s['proceeds']:.2f}",
                    f"{s['outlays']:.2f}", f"{s['acb']:.2f}", f"{s['gain']:.2f}", f"{s['denied']:.2f}",
                    f"{s['reported']:.2f}", s["portfolio"]])
    t = r["totals"]
    w.writerow([])
    w.writerow(["Total", "", "", "", "", "", f"{t['proceeds']:.2f}", f"{t['outlays']:.2f}", f"{t['acb']:.2f}", "",
                f"{t['denied']:.2f}", f"{t['net']:.2f}", ""])
    w.writerow(["Taxable capital gain at 50%", "", "", "", "", "", "", "", "", "", "", f"{t['taxable']:.2f}", ""])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="capital-gains-{year}.csv"'})

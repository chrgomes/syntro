"""
Admin portfolios: tracked (real holdings entered by hand) or paper (simulated trades at live
prices), each valued in CAD or USD. Admin sign-in required.

  GET    /api/admin/portfolios                         list with headline numbers
  POST   /api/admin/portfolios                         create (paper: with starting cash)
  GET    /api/admin/portfolios/{id}                    holdings, cash, gains, history, ledger
  PATCH  /api/admin/portfolios/{id}                    rename, note
  DELETE /api/admin/portfolios/{id}                    delete with its ledger
  POST   /api/admin/portfolios/{id}/transactions       add a ledger entry (tracked)
  DELETE /api/admin/portfolios/{id}/transactions/{tid} remove an entry (tracked only)
  POST   /api/admin/portfolios/{id}/trade              buy or sell at the live price (paper; converts
                                                       currency first when the stock's is short)
  POST   /api/admin/portfolios/{id}/refresh            fetch recent prices for its stocks and USD/CAD
  GET    /api/admin/portfolios/{id}/risk               VaR, risk contributions, stress tests and shocks
  GET    /api/admin/portfolios/{id}/size?ticker=...    position size for a buy, from a stop and a risk budget
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..marketdata import MarketDataError, market_data, validate_ticker
from ..models import Portfolio, PortfolioTransaction, now
from ..portfolio import engine, service
from ..portfolio.engine import FX_TICKER, LedgerError
from ..security import require_admin

router = APIRouter(prefix="/api/admin/portfolios", tags=["admin: portfolios"], dependencies=[Depends(require_admin)])


class PortfolioIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_currency: Literal["CAD", "USD"]
    kind: Literal["tracked", "paper"] = "tracked"
    note: str = Field(default="", max_length=300)
    starting_cash: float | None = Field(default=None, gt=0, le=1e9)


class PortfolioPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    note: str | None = Field(default=None, max_length=300)


class TransactionIn(BaseModel):
    kind: Literal["buy", "sell", "deposit", "withdraw", "dividend", "exchange"]
    day: date
    ticker: str | None = Field(default=None, max_length=15)
    quantity: float | None = Field(default=None, gt=0, le=1e9)
    price: float | None = Field(default=None, gt=0, le=1e7)
    amount: float | None = Field(default=None, gt=0, le=1e10)
    fee: float = Field(default=0.0, ge=0, le=1e6)
    currency: Literal["CAD", "USD"] | None = None
    note: str = Field(default="", max_length=300)


class TradeIn(BaseModel):
    side: Literal["buy", "sell"]
    ticker: str = Field(min_length=1, max_length=15)
    quantity: float = Field(gt=0, le=1e9)


def _time(iso: str) -> str:
    """'2026-12-11T06:01:13+00:00' -> '06:01 UTC' (the quote's time; the entry already has the date)."""
    return f"{iso[11:16]} UTC" if len(iso) >= 16 else iso


def _get(db: Session, pid: int) -> Portfolio:
    p = db.get(Portfolio, pid)
    if not p:
        raise HTTPException(404, "Portfolio not found")
    return p


@router.get("")
def list_portfolios(db: Session = Depends(get_db)):
    md = market_data(db)
    return [service.summary(db, md, p) for p in db.scalars(select(Portfolio).order_by(Portfolio.created_at, Portfolio.id))]


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: PortfolioIn, db: Session = Depends(get_db)):
    if body.kind == "paper" and not body.starting_cash:
        raise HTTPException(422, "A paper portfolio needs starting cash.")
    p = Portfolio(name=body.name.strip(), base_currency=body.base_currency, kind=body.kind, note=body.note.strip())
    db.add(p)
    db.flush()
    if body.starting_cash:
        db.add(PortfolioTransaction(portfolio_id=p.id, kind="deposit", day=date.today(), amount=body.starting_cash,
                                    currency=body.base_currency, fee=0.0, note="Starting cash"))
    db.commit()
    db.refresh(p)
    return service.detail(db, market_data(db), p)


@router.get("/{pid}")
def get_portfolio(pid: int, db: Session = Depends(get_db)):
    return service.detail(db, market_data(db), _get(db, pid))


@router.patch("/{pid}")
def update(pid: int, body: PortfolioPatch, db: Session = Depends(get_db)):
    p = _get(db, pid)
    if body.name is not None:
        p.name = body.name.strip()
    if body.note is not None:
        p.note = body.note.strip()
    db.commit()
    return service.detail(db, market_data(db), p)


@router.delete("/{pid}", status_code=status.HTTP_204_NO_CONTENT)
def delete(pid: int, db: Session = Depends(get_db)):
    db.delete(_get(db, pid))
    db.commit()


@router.post("/{pid}/transactions", status_code=status.HTTP_201_CREATED)
def add_transaction(pid: int, body: TransactionIn, db: Session = Depends(get_db)):
    p = _get(db, pid)
    if p.kind == "paper" and body.kind in ("buy", "sell"):
        raise HTTPException(409, "Paper portfolios trade at the live price: use Trade.")
    try:
        service.add(db, market_data(db), p, body.model_dump())
    except (LedgerError, MarketDataError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    db.refresh(p)
    return service.detail(db, market_data(db), p)


@router.delete("/{pid}/transactions/{tid}")
def delete_transaction(pid: int, tid: int, db: Session = Depends(get_db)):
    p = _get(db, pid)
    if p.kind == "paper":
        raise HTTPException(409, "Paper trades are a permanent record and can't be removed.")
    row = db.get(PortfolioTransaction, tid)
    if not row or row.portfolio_id != p.id:
        raise HTTPException(404, "Entry not found")
    rest = [service.to_tx(r) for r in p.transactions if r.id != tid]
    md = market_data(db)
    try:
        engine.replay(rest, p.base_currency, service.Rates(md, service.needs_fx(p, rest)).fx)
    except LedgerError as exc:
        raise HTTPException(409, f"Removing this entry would break a later one. {exc}") from exc
    db.delete(row)
    db.commit()
    db.refresh(p)
    return service.detail(db, md, p)


@router.post("/{pid}/trade", status_code=status.HTTP_201_CREATED)
def trade(pid: int, body: TradeIn, db: Session = Depends(get_db)):
    """Paper trade: fills the whole quantity at the live price, today, with no fee."""
    p = _get(db, pid)
    if p.kind != "paper":
        raise HTTPException(409, "Only paper portfolios trade at the live price; add a buy or sell instead.")
    md = market_data(db)
    try:
        ticker = validate_ticker(body.ticker)
        q = md.quote(ticker)
    except MarketDataError as exc:
        raise HTTPException(422, str(exc)) from exc
    converted = None
    try:
        # Fetch prices first: saving them commits, which mustn't happen between the two entries below
        failed = service.ensure_prices(md, [ticker, FX_TICKER])
        if failed and failed[0]["ticker"] == ticker:
            raise LedgerError(failed[0]["error"])
        currency = engine.listing_currency(ticker)
        if currency != p.base_currency:
            md.refresh([FX_TICKER])        # today's rate for any conversion
        if body.side == "buy" and currency != p.base_currency:
            ex = service.exchange_for(md, p, currency, body.quantity * q["price"], date.today())
            if ex:
                converted = service._tx_out(service.add(db, md, p, ex, commit=False))
        row = service.add(db, md, p, {"kind": body.side, "day": date.today(), "ticker": ticker,
                                      "quantity": body.quantity, "price": q["price"], "fee": 0.0,
                                      "note": f"Paper {body.side} at the live price, {_time(q['asOf'])}"})
    except (LedgerError, MarketDataError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    db.refresh(p)
    return {**service.detail(db, md, p), "filled": service._tx_out(row), "converted": converted}


@router.post("/{pid}/refresh")
def refresh(pid: int, db: Session = Depends(get_db)):
    p = _get(db, pid)
    txs = [service.to_tx(r) for r in p.transactions]
    tickers = service.tickers_of(txs)
    if service.needs_fx(p, txs):
        tickers.append(FX_TICKER)
    md = market_data(db)
    result = md.refresh(tickers)
    return {**result, "at": now().isoformat(timespec="seconds"), "portfolio": service.detail(db, md, p)}


@router.get("/{pid}/risk")
def portfolio_risk(pid: int, db: Session = Depends(get_db)):
    """VaR, where the risk comes from, stress tests and shocks (fetches ten years once, for the stress tests)."""
    p = _get(db, pid)
    try:
        return service.risk(db, market_data(db), p)
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{pid}/size")
def position_size(pid: int, ticker: str = Query(..., max_length=15),
                  risk_pct: float = Query(1.0, gt=0, le=10), max_pct: float = Query(20.0, gt=0, le=100),
                  atr_mult: float = Query(2.0, ge=0.5, le=10), entry: float | None = Query(None, gt=0),
                  stop: float | None = Query(None, gt=0), db: Session = Depends(get_db)):
    p = _get(db, pid)
    try:
        return service.size(db, market_data(db), p, ticker, risk_pct=risk_pct, max_pct=max_pct, atr_mult=atr_mult,
                            entry=entry, stop=stop)
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc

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
  POST   /api/admin/portfolios/{id}/orders             place a limit or stop order (paper)
  DELETE /api/admin/portfolios/{id}/orders/{oid}       cancel an open order
  GET    /api/admin/portfolios/{id}/risk               VaR, risk contributions, stress tests and shocks
  GET    /api/admin/portfolios/{id}/size?ticker=...    position size for a buy, from a stop and a risk budget
  POST   /api/admin/portfolios/{id}/import/preview     read a broker CSV into entries, without saving (tracked)
  POST   /api/admin/portfolios/{id}/import             save the CSV's entries, all or nothing (tracked)
  PUT    /api/admin/portfolios/{id}/transactions/{tid}/journal   add or change a buy's or sell's journal note
  DELETE /api/admin/portfolios/{id}/transactions/{tid}/journal   remove it
  GET    /api/admin/portfolios/{id}/benchmark?ticker=  returns against a benchmark (the saved one by default)
  GET    /api/admin/portfolios/{id}/actions            dividends and splits found in the market data
                                                       that the ledger doesn't have yet
  POST   /api/admin/portfolios/{id}/actions/apply      add chosen ones, all or nothing
  POST   /api/admin/portfolios/{id}/actions/dismiss    hide chosen ones for good
  POST   /api/admin/portfolios/{id}/actions/restore    bring back every dismissed one
  GET    /api/admin/portfolios/{id}/targets            target weights (stocks and cash) and the drift band
  PUT    /api/admin/portfolios/{id}/targets            replace them
  GET    /api/admin/portfolios/{id}/rebalance          trades to get back on target (?mode=cash|full,
                                                       new_cash=, whole=)
  GET    /api/admin/portfolios/{id}/income             dividends received by month, and expected next year
"""
from __future__ import annotations

import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..alerts import checker
from .. import audit
from ..alerts.rules import describe_order
from ..db import get_db
from ..marketdata import MarketDataError, market_data, validate_ticker
from ..models import PaperOrder, Portfolio, PortfolioTransaction, now
from ..portfolio import engine, importer, planning, service, whatif
from ..portfolio.engine import FX_TICKER, LedgerError
from ..security import require_admin

IMPORT_BODY = importer.MAX_BYTES + 64 * 1024           # the file and the form around it

router = APIRouter(prefix="/api/admin/portfolios", tags=["admin: portfolios"], dependencies=[Depends(require_admin)])


class PortfolioIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_currency: Literal["CAD", "USD"]
    kind: Literal["tracked", "paper"] = "tracked"
    note: str = Field(default="", max_length=300)
    starting_cash: float | None = Field(default=None, gt=0, le=1e9)
    taxable: bool = True
    account_type: str | None = Field(default=None, max_length=10)    # tracked; sets taxable from the type


class PortfolioPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    note: str | None = Field(default=None, max_length=300)
    taxable: bool | None = None
    account_type: str | None = Field(default=None, max_length=10)
    benchmark: str | None = Field(default=None, max_length=15)     # "" for the default by currency


class NoteIn(BaseModel):
    """A trade journal note. Stop and target: per share, in the listing's currency (buys only)."""
    setup: str = Field(default="", max_length=40)
    reason: str = Field(default="", max_length=2000)
    stop: float | None = Field(default=None, gt=0, le=1e7)
    target: float | None = Field(default=None, gt=0, le=1e7)
    confidence: int | None = Field(default=None, ge=1, le=5)
    lesson: str = Field(default="", max_length=2000)


class TransactionIn(BaseModel):
    kind: Literal["buy", "sell", "deposit", "withdraw", "dividend", "exchange", "split"]
    day: date
    ticker: str | None = Field(default=None, max_length=15)
    quantity: float | None = Field(default=None, gt=0, le=1e9)
    price: float | None = Field(default=None, gt=0, le=1e7)
    amount: float | None = Field(default=None, gt=0, le=1e10)
    fee: float = Field(default=0.0, ge=0, le=1e6)
    currency: Literal["CAD", "USD"] | None = None
    note: str = Field(default="", max_length=300)
    journal: NoteIn | None = None


class TradeIn(BaseModel):
    side: Literal["buy", "sell"]
    ticker: str = Field(min_length=1, max_length=15)
    quantity: float = Field(gt=0, le=1e9)
    journal: NoteIn | None = None


class OrderIn(BaseModel):
    side: Literal["buy", "sell"]
    type: Literal["limit", "stop"]
    ticker: str = Field(min_length=1, max_length=15)
    quantity: float = Field(gt=0, le=1e9)
    price: float = Field(gt=0, le=1e7)
    expires_on: date | None = None          # last day it may fill; none: until cancelled
    note: str = Field(default="", max_length=300)
    journal: NoteIn | None = None           # saved on the trade when it fills


MAX_OPEN_ORDERS = 50
PRICE_BAND = (0.2, 5.0)                     # an order price this far from the market is likely a typo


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
    kind = "taxable" if body.kind == "paper" else body.account_type or ("taxable" if body.taxable else "registered")
    try:
        planning.set_account_type(p, kind)
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc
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
    if body.account_type is not None or body.taxable is not None:
        if p.kind == "paper":
            raise HTTPException(409, "Paper portfolios have no account type.")
        kind = body.account_type
        if kind is None:            # the older taxable switch: keep a registered type already chosen
            kind = "taxable" if body.taxable else (p.account_type if not p.taxable else "registered")
        try:
            planning.set_account_type(p, kind)
        except LedgerError as exc:
            raise HTTPException(422, str(exc)) from exc
    if body.benchmark is not None:
        if body.benchmark.strip():
            try:
                ticker = validate_ticker(body.benchmark)
            except MarketDataError as exc:
                raise HTTPException(422, str(exc)) from exc
            if "." in ticker and not ticker.endswith(engine.CAD_SUFFIXES):
                raise HTTPException(422, "Only US and Canadian listings are supported as benchmarks.")
            p.benchmark = ticker
        else:
            p.benchmark = None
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
    if p.kind == "paper" and body.kind == "split":
        raise HTTPException(409, "Add a paper portfolio's splits from the suggestions, which also adjust its open orders.")
    md = market_data(db)
    try:
        note = body.journal.model_dump() if body.journal and body.kind in ("buy", "sell") else None
        if note:
            service.check_note(body.kind, body.price or 0.0, note)
        row = service.add(db, md, p, body.model_dump(exclude={"journal"}))
        if note:
            service.save_note(db, md, row, note)
    except (LedgerError, MarketDataError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    db.refresh(p)
    return service.detail(db, md, p)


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
    try:
        note = body.journal.model_dump() if body.journal else None
        if note:
            service.check_note(body.side, q["price"], note)
        row, conv = service.paper_trade(db, md, p, body.side, ticker, body.quantity, q["price"],
                                        f"Paper {body.side} at the live price, {_time(q['asOf'])}")
        if note:
            service.save_note(db, md, row, note)
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc
    converted = service._tx_out(conv) if conv else None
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


@router.post("/{pid}/orders", status_code=status.HTTP_201_CREATED)
def place_order(pid: int, body: OrderIn, db: Session = Depends(get_db)):
    """
    A limit or stop order, checked in the background against live prices and filled as a paper
    trade once its price is met. Checked once straight away: if the price is already met, it fills now.
    """
    p = _get(db, pid)
    if p.kind != "paper":
        raise HTTPException(409, "Orders are for paper portfolios.")
    if body.expires_on and body.expires_on < date.today():
        raise HTTPException(422, "The expiry date has passed.")
    open_count = db.scalar(select(func.count()).select_from(PaperOrder).where(
        PaperOrder.portfolio_id == p.id, PaperOrder.status == "open")) or 0
    if open_count >= MAX_OPEN_ORDERS:
        raise HTTPException(409, f"This portfolio has {MAX_OPEN_ORDERS} open orders already.")
    md = market_data(db)
    try:
        ticker = validate_ticker(body.ticker)
        if "." in ticker and not ticker.endswith(engine.CAD_SUFFIXES):
            raise LedgerError("Only US and Canadian listings are supported (.TO, .V, .NE and .CN for Canada).")
        q = md.quote(ticker)
        failed = service.ensure_prices(md, [ticker])
        if failed:
            raise LedgerError(failed[0]["error"])
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc
    lo, hi = PRICE_BAND
    if not lo * q["price"] <= body.price <= hi * q["price"]:
        raise HTTPException(422, f"{body.price:,.2f} is far from {ticker}'s price of {q['price']:,.2f}: check the order price.")
    if body.side == "sell":
        held = engine.shares([service.to_tx(t) for t in p.transactions]).get(ticker, 0.0)
        pending = sum(o.quantity for o in db.scalars(select(PaperOrder).where(
            PaperOrder.portfolio_id == p.id, PaperOrder.status == "open", PaperOrder.side == "sell",
            PaperOrder.ticker == ticker)))
        if body.quantity > held - pending + 1e-9:
            raise HTTPException(422, f"You hold {held:g} {ticker}" + (f", with {pending:g} already in open sell orders" if pending else "")
                                + f": not enough to sell {body.quantity:g}.")
    journal = body.journal.model_dump() if body.journal else None
    if journal:
        try:
            service.check_note(body.side, body.price, journal)
        except LedgerError as exc:
            raise HTTPException(422, str(exc)) from exc
    order = PaperOrder(portfolio_id=p.id, side=body.side, type=body.type, ticker=ticker, quantity=body.quantity,
                       price=body.price, expires_on=body.expires_on, note=body.note.strip(), last_price=q["price"],
                       checked_at=now(), journal=journal)
    db.add(order)
    db.commit()
    checker.check_new_order(db, md, order)
    db.refresh(p)
    out = service.order_out(order)
    out["description"] = f"{describe_order(order.side, order.type)} {order.price:,.2f}"
    return {**service.detail(db, md, p), "order": out}


@router.delete("/{pid}/orders/{oid}")
def cancel_order(pid: int, oid: int, db: Session = Depends(get_db)):
    p = _get(db, pid)
    o = db.get(PaperOrder, oid)
    if not o or o.portfolio_id != p.id:
        raise HTTPException(404, "Order not found")
    if o.status != "open":
        raise HTTPException(409, f"This order is already {o.status}.")
    o.status, o.closed_at = "cancelled", now()
    db.commit()
    return service.detail(db, market_data(db), p)


# ---------- CSV import ----------
class ImportOptions(BaseModel):
    mapping: dict[str, str | None] = Field(default_factory=dict)
    actions: dict[str, Literal["buy", "sell", "deposit", "withdraw", "dividend", "exchange", "skip"]] = Field(
        default_factory=dict)
    day_first: bool | None = None
    cad_suffix: Literal[".TO", ".V", ".NE", ".CN", ""] = ".TO"
    exclude: list[int] = Field(default_factory=list, max_length=importer.MAX_ROWS)     # file lines left out


async def _import_input(p: Portfolio, file: UploadFile, options: str) -> tuple:
    if p.kind != "tracked":
        raise HTTPException(409, "Import is for tracked portfolios: paper trades happen at live prices.")
    try:
        opts = ImportOptions.model_validate(json.loads(options or "{}"))
    except ValueError as exc:
        raise HTTPException(422, f"Bad import options: {exc}") from exc
    raw = await file.read(importer.MAX_BYTES + 1)
    try:
        frame = importer.read(raw)
    except importer.ImportError_ as exc:
        raise HTTPException(422, str(exc)) from exc
    parse = importer.Options(mapping=opts.mapping, actions=dict(opts.actions), day_first=opts.day_first,
                             cad_suffix=opts.cad_suffix, base=p.base_currency)
    return frame, parse, set(opts.exclude)


@router.post("/{pid}/import/preview", max_body_size=IMPORT_BODY)
async def import_preview(pid: int, file: UploadFile = File(...), options: str = Form("{}"),
                         db: Session = Depends(get_db)):
    """What the file would add: one row per entry, with the columns and actions as read (change them
    with `options`). Rows already in the ledger are marked as duplicates. Nothing is saved."""
    p = _get(db, pid)
    frame, parse, _ = await _import_input(p, file, options)
    return {**service.import_preview(market_data(db), p, frame, parse), "fileName": file.filename}


@router.post("/{pid}/import", max_body_size=IMPORT_BODY)
async def import_commit(pid: int, request: Request, file: UploadFile = File(...), options: str = Form("{}"),
                        db: Session = Depends(get_db)):
    """Saves the file's ready rows (not duplicates, skipped, errors or `exclude`d lines) in date order,
    after checking them with the whole ledger. All or nothing."""
    p = _get(db, pid)
    frame, parse, exclude = await _import_input(p, file, options)
    md = market_data(db)
    preview = service.import_preview(md, p, frame, parse)
    if preview["missing"]:
        raise HTTPException(422, f"Choose the {' and '.join(preview['missing'])} column first.")
    chosen = [r for r in preview["rows"] if r["status"] == "ok" and not exclude.intersection(r["lines"])]
    if not chosen:
        raise HTTPException(422, "Nothing to import: no row is ready.")
    entries = [(f"Line {' and '.join(map(str, r['lines']))}", {**r, "day": date.fromisoformat(r["day"])})
               for r in chosen]
    try:
        added = service.add_many(db, md, p, entries)
    except (LedgerError, MarketDataError) as exc:
        db.rollback()
        raise HTTPException(422, f"Nothing was imported. {exc}") from exc
    audit.record(db, "import", user=getattr(request.state, "admin_id", None), request=request,
                 detail=f"{added} entries into {p.name} from {(file.filename or 'a file')[:100]}")
    db.refresh(p)
    return {**service.detail(db, md, p), "imported": added,
            "left": {"duplicate": preview["counts"]["duplicate"], "skipped": preview["counts"]["skipped"],
                     "error": preview["counts"]["error"], "excluded": len(preview["rows"]) - preview["counts"]["duplicate"]
                     - preview["counts"]["skipped"] - preview["counts"]["error"] - added}}


@router.put("/{pid}/transactions/{tid}/journal")
def save_journal(pid: int, tid: int, body: NoteIn, db: Session = Depends(get_db)):
    p = _get(db, pid)
    row = db.get(PortfolioTransaction, tid)
    if not row or row.portfolio_id != p.id:
        raise HTTPException(404, "Entry not found")
    md = market_data(db)
    try:
        service.save_note(db, md, row, body.model_dump())
    except LedgerError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    db.refresh(p)
    return service.detail(db, md, p)


@router.delete("/{pid}/transactions/{tid}/journal")
def delete_journal(pid: int, tid: int, db: Session = Depends(get_db)):
    p = _get(db, pid)
    row = db.get(PortfolioTransaction, tid)
    if not row or row.portfolio_id != p.id:
        raise HTTPException(404, "Entry not found")
    if row.journal:
        db.delete(row.journal)
        db.commit()
    db.refresh(p)
    return service.detail(db, market_data(db), p)


@router.get("/{pid}/benchmark")
def benchmark(pid: int, ticker: str | None = Query(default=None, max_length=15), db: Session = Depends(get_db)):
    try:
        return service.benchmark(market_data(db), _get(db, pid), ticker)
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc


# ---------- dividends and splits ----------
class ActionPick(BaseModel):
    id: str = Field(min_length=1, max_length=60)
    day: date | None = None                                 # entry date; the ex-date when not given
    withholding: float | None = Field(default=None, ge=0, le=50)   # % withheld from a dividend


class ActionsApply(BaseModel):
    items: list[ActionPick] = Field(min_length=1, max_length=500)


class ActionsDismiss(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


@router.get("/{pid}/actions")
def list_actions(pid: int, db: Session = Depends(get_db)):
    return service.actions(market_data(db), _get(db, pid))


@router.post("/{pid}/actions/apply")
def apply_actions(pid: int, body: ActionsApply, db: Session = Depends(get_db)):
    p = _get(db, pid)
    md = market_data(db)
    try:
        added = service.apply_actions(db, md, p, [i.model_dump() for i in body.items])
    except (LedgerError, MarketDataError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    db.refresh(p)
    return {"added": added, "actions": service.actions(md, p), "portfolio": service.detail(db, md, p)}


@router.post("/{pid}/actions/dismiss")
def dismiss_actions(pid: int, body: ActionsDismiss, db: Session = Depends(get_db)):
    p = _get(db, pid)
    md = market_data(db)
    n = service.dismiss_actions(db, md, p, body.ids)
    db.refresh(p)
    return {"dismissed": n, "actions": service.actions(md, p)}


@router.post("/{pid}/actions/restore")
def restore_actions(pid: int, db: Session = Depends(get_db)):
    p = _get(db, pid)
    n = service.restore_actions(db, p)
    db.refresh(p)
    return {"restored": n, "actions": service.actions(market_data(db), p)}


class TargetIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=15)
    weight: float = Field(ge=0, le=1)


class TargetsIn(BaseModel):
    targets: list[TargetIn] = Field(default_factory=list, max_length=planning.MAX_TARGETS)
    cash: float | None = Field(default=None, ge=0, le=1)       # share of the whole to keep in cash
    band: float | None = Field(default=None, gt=0, le=0.5)     # drift flagged past this many points


@router.get("/{pid}/targets")
def get_targets(pid: int, db: Session = Depends(get_db)):
    return planning.targets_out(_get(db, pid))


@router.put("/{pid}/targets")
def put_targets(pid: int, body: TargetsIn, db: Session = Depends(get_db)):
    p = _get(db, pid)
    try:
        planning.save_targets(db, market_data(db), p, [t.model_dump() for t in body.targets], body.cash, body.band)
    except (LedgerError, MarketDataError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    db.refresh(p)
    return planning.targets_out(p)


@router.get("/{pid}/rebalance")
def get_rebalance(pid: int, mode: Literal["cash", "full"] = "cash", new_cash: float = Query(0.0, ge=0, le=1e9),
                  whole: bool = True, db: Session = Depends(get_db)):
    try:
        return planning.rebalance(db, market_data(db), _get(db, pid), mode=mode, new_cash=new_cash, whole=whole)
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{pid}/income")
def get_income(pid: int, db: Session = Depends(get_db)):
    try:
        return planning.portfolio_income(db, market_data(db), _get(db, pid))
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc


class WhatIfIn(BaseModel):
    side: Literal["buy", "sell"]
    ticker: str = Field(min_length=1, max_length=15)
    quantity: float = Field(gt=0, le=1e9)
    price: float | None = Field(default=None, gt=0, le=1e7)
    fee: float = Field(default=0.0, ge=0, le=1e5)


@router.post("/{pid}/what-if")
def what_if(pid: int, body: WhatIfIn, db: Session = Depends(get_db)):
    """The portfolio before and after a trade you're thinking about, and anything worth a second look. Saves nothing."""
    p = _get(db, pid)
    try:
        ticker = validate_ticker(body.ticker)
        return whatif.check(db, market_data(db), p, body.side, ticker, body.quantity, body.price, body.fee)
    except (LedgerError, MarketDataError) as exc:
        raise HTTPException(422, str(exc)) from exc

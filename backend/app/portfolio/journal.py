"""
The trade journal, with no database or network access: a portfolio's buys and sells grouped into
trades, each with its notes, result and how it went against its plan, and statistics across them.

A trade runs from a buy into a stock not held until the shares are all sold again, so adding to a
position and selling part of it stay within one trade. Gains are in the portfolio's base currency,
at average cost, as in the ledger.

R: the gain divided by the risk planned at entry, where each buy with a stop risks (price - stop) x
shares (plus its fee). +2R made twice what was risked; -1R lost what was planned.

Plan: the stop and target of the latest buy note that has them, checked against daily closes while
the trade was open:
  kept_stop    a close at or below the stop, and sold within 3 trading days of it
  broke_stop   a close at or below the stop, and still held more than 3 trading days later
  hit_target   a close at or above the target first
  closed_early sold before either
  open         still open without either; no_plan: no stop or target was noted
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from .engine import EPS, Tx, ordered

GRACE_DAYS = 3                  # trading days allowed to act on a stop
CONFIDENCE = (1, 2, 3, 4, 5)
PLAN_LABEL = {"kept_stop": "Kept to the stop", "broke_stop": "Held past the stop", "hit_target": "Reached the target",
              "closed_early": "Sold before stop or target", "open": "Still open", "no_plan": "No stop or target"}

ToBase = Callable[[str, date], float]        # (currency, day) -> base currency per unit


@dataclass
class Note:
    setup: str = ""
    reason: str = ""
    stop: float | None = None
    target: float | None = None
    confidence: int | None = None
    lesson: str = ""
    snapshot: dict | None = None


@dataclass
class _Trade:
    ticker: str
    currency: str
    txs: list[Tx] = field(default_factory=list)
    qty: float = 0.0
    cost: float = 0.0             # base, of the shares still held
    bought: float = 0.0           # base, every buy with fees
    realized: float = 0.0
    risk: float = 0.0
    risked: bool = False
    factor_after: dict[int, float] = field(default_factory=dict)


def _split_factors(txs: list[Tx]) -> dict[int, float]:
    """For each entry id, the product of its stock's splits after it (closes are split-adjusted)."""
    out, factor = {}, defaultdict(lambda: 1.0)
    for t in reversed(txs):
        if t.kind == "split":
            factor[t.ticker] *= t.quantity
        elif t.id is not None:
            out[t.id] = factor[t.ticker]
    return out


def trades(txs: list[Tx], notes: dict[int, Note], to_base: ToBase, closes: dict[str, pd.Series],
           last: dict[str, float], today: date) -> list[dict]:
    """Every trade in one portfolio's ledger, newest first. `closes`: daily closes per stock on
    today's split basis; `last`: latest prices; `to_base(currency, None)` gives today's rate."""
    txs = ordered(txs)
    factors = _split_factors(txs)
    open_: dict[str, _Trade] = {}
    done: list[_Trade] = []
    for t in txs:
        if t.kind not in ("buy", "sell", "split") or not t.ticker:
            continue
        if t.kind == "split":
            if t.ticker in open_:
                open_[t.ticker].qty *= t.quantity
                open_[t.ticker].txs.append(t)
            continue
        rate = to_base(t.currency, t.day)
        if t.kind == "buy":
            tr = open_.get(t.ticker)
            if tr is None:
                tr = open_[t.ticker] = _Trade(t.ticker, t.currency, factor_after=factors)
            cost = (t.quantity * t.price + t.fee) * rate
            tr.qty += t.quantity
            tr.cost += cost
            tr.bought += cost
            n = notes.get(t.id)
            if n and n.stop is not None and n.stop < t.price:
                tr.risk += ((t.price - n.stop) * t.quantity + t.fee) * rate
                tr.risked = True
            tr.txs.append(t)
        else:
            tr = open_.get(t.ticker)
            if tr is None or tr.qty <= EPS:
                continue                         # the ledger itself refuses this
            share = min(t.quantity / tr.qty, 1.0)
            cost = tr.cost * share
            tr.realized += (t.quantity * t.price - t.fee) * rate - cost
            tr.cost -= cost
            tr.qty -= t.quantity
            tr.txs.append(t)
            if tr.qty <= EPS:
                done.append(open_.pop(t.ticker))
    out = [_out(tr, notes, to_base, closes.get(tr.ticker), last.get(tr.ticker), today, closed=True) for tr in done]
    out += [_out(tr, notes, to_base, closes.get(tr.ticker), last.get(tr.ticker), today, closed=False)
            for tr in open_.values()]
    out.sort(key=lambda r: (r["opened"], r["ticker"]), reverse=True)
    return out


def _out(tr: _Trade, notes: dict[int, Note], to_base: ToBase, close: pd.Series | None, last: float | None,
         today: date, *, closed: bool) -> dict:
    buys = [t for t in tr.txs if t.kind == "buy"]
    sells = [t for t in tr.txs if t.kind == "sell"]
    first = buys[0]
    opened = first.day
    ended = sells[-1].day if closed else None
    unrealized = None
    if not closed and last is not None:
        unrealized = tr.qty * last * to_base(tr.currency, None) - tr.cost
    gain = tr.realized + (unrealized or 0.0) if (closed or unrealized is not None) else None
    entry_notes = [notes[t.id] for t in buys if t.id in notes]
    first_note = notes.get(first.id)
    setup = next((n.setup for n in entry_notes if n.setup), "")
    confidence = first_note.confidence if first_note else None
    snapshot = first_note.snapshot if first_note else None
    plan = _plan(tr, notes, close, ended, today)
    r = gain / tr.risk if tr.risked and tr.risk > 0 and gain is not None else None
    lesson = next((notes[t.id].lesson for t in reversed(tr.txs) if t.id in notes and notes[t.id].lesson), "")
    return {
        "ticker": tr.ticker, "currency": tr.currency, "opened": opened.isoformat(),
        "closed": ended.isoformat() if ended else None, "open": not closed,
        "days": ((ended or today) - opened).days,
        "entryPrice": first.price, "shares": sum(t.quantity for t in buys), "buys": len(buys), "sells": len(sells),
        "sharesHeld": tr.qty if not closed else 0.0,
        "cost": tr.bought, "realized": tr.realized, "unrealized": unrealized, "gain": gain,
        "returnPct": gain / tr.bought if gain is not None and tr.bought > 0 else None,
        "risk": tr.risk if tr.risked else None, "r": r,
        "setup": setup, "confidence": confidence, "snapshot": snapshot, "agreed": agreed(snapshot),
        "plan": plan["outcome"], "planLabel": PLAN_LABEL[plan["outcome"]], "stop": plan["stop"],
        "target": plan["target"], "stopDay": plan["stopDay"], "targetDay": plan["targetDay"],
        "extraLoss": max(0.0, -gain - tr.risk) if plan["outcome"] == "broke_stop" and gain is not None and tr.risked else None,
        "lesson": lesson,
        "entries": [{"id": t.id, "kind": t.kind, "day": t.day.isoformat(), "quantity": t.quantity, "price": t.price,
                     "note": _note_out(notes.get(t.id))} for t in tr.txs],
    }


def _note_out(n: Note | None) -> dict | None:
    if n is None:
        return None
    return {"setup": n.setup, "reason": n.reason, "stop": n.stop, "target": n.target, "confidence": n.confidence,
            "lesson": n.lesson, "snapshot": n.snapshot}


def _plan(tr: _Trade, notes: dict[int, Note], close: pd.Series | None, ended: date | None, today: date) -> dict:
    out = {"outcome": "no_plan", "stop": None, "target": None, "stopDay": None, "targetDay": None}
    planned = [t for t in tr.txs if t.kind == "buy" and t.id in notes
               and (notes[t.id].stop is not None or notes[t.id].target is not None)]
    if not planned:
        return out
    t = planned[-1]
    n = notes[t.id]
    out["stop"], out["target"] = n.stop, n.target
    end = ended or today
    if close is None or close.empty:
        out["outcome"] = "closed_early" if ended else "open"
        return out
    f = tr.factor_after.get(t.id, 1.0)          # closes are in today's shares
    window = close[(close.index > pd.Timestamp(t.day)) & (close.index <= pd.Timestamp(end))]
    stop_day = target_day = None
    if n.stop is not None:
        hit = window[window <= n.stop / f]
        stop_day = hit.index[0] if len(hit) else None
    if n.target is not None:
        hit = window[window >= n.target / f]
        target_day = hit.index[0] if len(hit) else None
    out["stopDay"] = stop_day.date().isoformat() if stop_day is not None else None
    out["targetDay"] = target_day.date().isoformat() if target_day is not None else None
    if stop_day is not None and (target_day is None or stop_day <= target_day):
        after = close[(close.index > stop_day) & (close.index <= pd.Timestamp(end))]
        out["outcome"] = "broke_stop" if len(after) > GRACE_DAYS else ("kept_stop" if ended else "open")
    elif target_day is not None:
        out["outcome"] = "hit_target"
    else:
        out["outcome"] = "closed_early" if ended else "open"
    return out


def agreed(snapshot: dict | None) -> bool | None:
    """Whether the tools favoured the buy on its day: the opportunity score strong (70 or more)
    and/or the forecast up. None when neither was there; False if either was against it."""
    if not snapshot:
        return None
    signs = []
    score = snapshot.get("score")
    if score is not None:
        if score >= 70:
            signs.append(True)
        elif score < 40:
            signs.append(False)
    direction = (snapshot.get("forecast") or {}).get("direction")
    if direction in ("up", "down"):
        signs.append(direction == "up")
    return all(signs) if signs else None


def _group(rows: list[dict]) -> dict:
    """Win rate, average win and loss (%), average R and total gain of closed trades."""
    wins = [r for r in rows if r["gain"] > 0]
    losses = [r for r in rows if r["gain"] <= 0]
    rs = [r["r"] for r in rows if r["r"] is not None]
    avg = lambda xs: sum(xs) / len(xs) if xs else None  # noqa: E731
    return {
        "trades": len(rows), "wins": len(wins), "winRate": len(wins) / len(rows) if rows else None,
        "avgWinPct": avg([r["returnPct"] for r in wins]), "avgLossPct": avg([r["returnPct"] for r in losses]),
        "avgReturnPct": avg([r["returnPct"] for r in rows]), "avgR": avg(rs), "withR": len(rs),
        "gainCad": sum(r["gainCad"] for r in rows),
        "avgDays": avg([r["days"] for r in rows]),
    }


def stats(rows: list[dict]) -> dict:
    """Across closed trades (each with gainCad set by the caller)."""
    closed = [r for r in rows if not r["open"] and r["gain"] is not None]
    by_setup = defaultdict(list)
    for r in closed:
        by_setup[r["setup"] or ""].append(r)
    by_conf = defaultdict(list)
    for r in closed:
        by_conf[r["confidence"]].append(r)
    plans = defaultdict(list)
    for r in closed:
        plans[r["plan"]].append(r)
    agree = {"agreed": [r for r in closed if r["agreed"] is True], "against": [r for r in closed if r["agreed"] is False],
             "none": [r for r in closed if r["agreed"] is None]}
    return {
        "overall": _group(closed),
        "open": sum(1 for r in rows if r["open"]),
        "bySetup": sorted(({"setup": k, **_group(v)} for k, v in by_setup.items()),
                          key=lambda g: (g["setup"] == "", -g["trades"], g["setup"])),
        "byConfidence": [{"confidence": c, **_group(by_conf[c])} for c in (*CONFIDENCE, None) if by_conf.get(c)],
        "plan": [{"plan": k, "label": PLAN_LABEL[k], **_group(plans[k]),
                  "extraLossCad": sum(r.get("extraLossCad") or 0.0 for r in plans[k])}
                 for k in ("kept_stop", "broke_stop", "hit_target", "closed_early", "no_plan") if plans.get(k)],
        "agreement": [{"key": k, **_group(v)} for k, v in agree.items() if v],
    }

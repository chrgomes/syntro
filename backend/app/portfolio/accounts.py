"""
Canadian account types and contribution room. No database or network access here.

Each tracked portfolio is one account of a type. A non-registered ("taxable") account's sales
count for capital gains; the registered ones (TFSA, RRSP, FHSA, ...) don't.

Contribution room starts from a figure the admin copies from the CRA (My Account, or the notice
of assessment) with the day it applies from, and follows the ledgers' deposits and withdrawals
since, in CAD at each day's rate:

- TFSA: room grows by each year's limit on January 1, and a withdrawal is added back on the
  January 1 after it. Excess contributions are taxed at 1% a month.
- FHSA: $8,000 of new room each January 1, plus up to $8,000 unused from the year before, and
  $40,000 over a lifetime. Withdrawals don't restore room.
- RRSP: the deduction limit depends on the year's earned income, so it doesn't grow here: enter
  the limit from each new notice of assessment. Withdrawals don't restore room. The first $2,000
  over the limit isn't penalized; beyond that, 1% a month.

A withdrawal from one account and a deposit of the same amount into another account of the same
type within a week count as a transfer between them, not as a contribution.

Not covered: in-kind contributions (shares moved in without a deposit), spousal RRSPs, pension
adjustments, RRSP/FHSA transfers, and the 60-day RRSP deadline (enter contributions on the day made).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

TYPES: dict[str, dict] = {
    # key: label, registered, withholding on US dividends (estimate: treaty-exempt retirement accounts pay none)
    "taxable": {"label": "Non-registered", "registered": False, "usWithholding": 0.15},
    "tfsa": {"label": "TFSA", "registered": True, "usWithholding": 0.15},
    "rrsp": {"label": "RRSP", "registered": True, "usWithholding": 0.0},
    "fhsa": {"label": "FHSA", "registered": True, "usWithholding": 0.15},
    "rrif": {"label": "RRIF", "registered": True, "usWithholding": 0.0},
    "lira": {"label": "LIRA", "registered": True, "usWithholding": 0.0},
    "resp": {"label": "RESP", "registered": True, "usWithholding": 0.15},
    "registered": {"label": "Other registered", "registered": True, "usWithholding": 0.15},
}
ROOM_TYPES = ("tfsa", "rrsp", "fhsa")

TFSA_LIMITS = {**{y: 5000 for y in range(2009, 2013)}, 2013: 5500, 2014: 5500, 2015: 10000,
               **{y: 5500 for y in range(2016, 2019)}, **{y: 6000 for y in range(2019, 2023)},
               2023: 6500, 2024: 7000, 2025: 7000, 2026: 7000}
FHSA_ANNUAL, FHSA_CARRY, FHSA_LIFETIME = 8000.0, 8000.0, 40000.0
RRSP_BUFFER = 2000.0
TRANSFER_DAYS = 7


def label(kind: str) -> str:
    return TYPES.get(kind, TYPES["registered"])["label"]


def is_taxable(kind: str) -> bool:
    return not TYPES.get(kind, TYPES["registered"])["registered"]


def tfsa_limit(year: int) -> tuple[float, bool]:
    """(the year's TFSA limit, whether it's known). Later years assume the latest known limit."""
    if year in TFSA_LIMITS:
        return float(TFSA_LIMITS[year]), True
    return float(TFSA_LIMITS[max(TFSA_LIMITS)]), False


@dataclass(frozen=True)
class Flow:
    """A deposit (+) or withdrawal (-) in CAD, in one account."""
    day: date
    amount: float
    currency_amount: float      # in its own currency, to match transfers
    currency: str
    portfolio_id: int
    id: int = 0


def transfers(flows: list[Flow]) -> set[int]:
    """Indexes of flows that pair up as a transfer between two accounts (of the same type): a
    withdrawal and a deposit of the same amount and currency within TRANSFER_DAYS."""
    out: set[int] = set()
    outs = [i for i, f in enumerate(flows) if f.amount < 0]
    ins = [i for i, f in enumerate(flows) if f.amount > 0]
    for i in sorted(outs, key=lambda i: flows[i].day):
        w = flows[i]
        for j in sorted(ins, key=lambda j: abs((flows[j].day - w.day).days)):
            d = flows[j]
            if j in out or d.portfolio_id == w.portfolio_id or d.currency != w.currency:
                continue
            if abs(d.currency_amount + w.currency_amount) <= 0.01 and abs((d.day - w.day).days) <= TRANSFER_DAYS:
                out.update((i, j))
                break
    return out


def room(kind: str, amount: float, as_of: date, flows: list[Flow], today: date,
         lifetime: float | None = None) -> dict:
    """
    Contribution room today for one account type, from `amount` available on `as_of` and the
    flows of every account of that type. `lifetime` (FHSA): contributed before `as_of`.
    """
    skip = transfers(flows)
    counted = sorted((f for i, f in enumerate(flows) if i not in skip and f.day >= as_of), key=lambda f: f.day)
    left = amount
    contributed_life = lifetime or 0.0
    estimated = []
    year = as_of.year
    year_in = year_out = 0.0                 # contributions and withdrawals in the running year
    prior_out = 0.0

    def new_year(y: int) -> None:
        nonlocal left, prior_out
        if kind == "tfsa":
            limit, known = tfsa_limit(y)
            if not known:
                estimated.append(y)
            left += limit + prior_out
        elif kind == "fhsa":
            cap = FHSA_LIFETIME - contributed_life
            left = max(0.0, min(min(max(left, 0.0), FHSA_CARRY) + FHSA_ANNUAL, cap)) + min(left, 0.0)

    for f in counted:
        while f.day.year > year:
            prior_out, year_in, year_out = year_out, 0.0, 0.0
            year += 1
            new_year(year)
        if f.amount > 0:
            left -= f.amount
            year_in += f.amount
            contributed_life += f.amount
        else:
            year_out += -f.amount
    while today.year > year:
        prior_out, year_in, year_out = year_out, 0.0, 0.0
        year += 1
        new_year(year)

    out = {
        "type": kind, "label": label(kind), "asOf": as_of.isoformat(), "start": amount,
        "room": left, "contributedThisYear": year_in, "withdrawnThisYear": year_out,
        "over": max(0.0, -left), "penalty": None, "nextYear": None, "estimatedYears": estimated,
        "transfersIgnored": len([i for i in skip if flows[i].day >= as_of]) // 2,
        "lifetime": contributed_life if kind == "fhsa" else None,
    }
    if kind == "tfsa":
        limit, known = tfsa_limit(today.year + 1)
        out["nextYear"] = {"year": today.year + 1, "room": left + limit + year_out, "limit": limit, "known": known}
        out["penalty"] = 0.01 * out["over"] if out["over"] > 0 else None
    elif kind == "fhsa":
        cap = FHSA_LIFETIME - contributed_life
        nxt = max(0.0, min(min(max(left, 0.0), FHSA_CARRY) + FHSA_ANNUAL, cap)) + min(left, 0.0)
        out["nextYear"] = {"year": today.year + 1, "room": nxt, "limit": FHSA_ANNUAL, "known": True}
        out["penalty"] = 0.01 * out["over"] if out["over"] > 0 else None
    elif kind == "rrsp":
        excess = max(0.0, out["over"] - RRSP_BUFFER)
        out["penalty"] = 0.01 * excess if excess > 0 else None
        out["buffer"] = RRSP_BUFFER
    return out


def default_as_of(today: date) -> date:
    return date(today.year, 1, 1)

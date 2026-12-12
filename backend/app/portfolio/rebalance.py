"""
Target allocation and rebalancing. No database or network access here.

Targets are weights of the whole portfolio (holdings plus cash) by stock, with an optional share
to keep in cash. Holdings without a target are left alone. Drift is the current weight less the
target, in percentage points; a drift past the band is flagged.

Two ways to get back on target:
- "cash": buys only, from the cash above the cash target (plus any new money), shared among the
  stocks below target in proportion to how far below they are. Nothing is sold.
- "full": buys and sells every targeted stock to its target; sales pay for the buys.

Trades are in whole shares by default: rounded down, then any cash left buys single shares of the
stock furthest below target while that brings it nearer its target. Amounts are in the base
currency at today's rate; a buy in the other currency needs that currency's cash, so the plan says
how much to convert.
"""
from __future__ import annotations

from dataclasses import dataclass

CASH = "CASH"
EPS = 1e-9
MAX_TOP_UPS = 10_000


@dataclass
class Line:
    ticker: str
    currency: str
    quantity: float           # shares held now
    price: float              # latest close, listing currency
    fx: float                 # base per listing-currency unit, today

    @property
    def unit(self) -> float:
        return self.price * self.fx

    @property
    def value(self) -> float:
        return self.quantity * self.unit


def plan(lines: list[Line], cash: dict[str, float], base: str, targets: dict[str, float], *, mode: str = "cash",
         new_cash: float = 0.0, whole: bool = True, band: float = 0.05) -> dict:
    """
    `cash`: by currency, in the base currency at today's rate. `targets`: ticker -> weight, with
    CASH for the cash to keep. `new_cash`: money to add first, in the base currency.
    """
    by = {l.ticker: l for l in lines}
    cash_now = sum(cash.values())
    total = sum(l.value for l in lines) + cash_now
    after_total = total + new_cash
    keep = targets.get(CASH, 0.0) * after_total
    stocks = {t: w for t, w in targets.items() if t != CASH}
    trades: dict[str, float] = {t: 0.0 for t in stocks}         # shares (+ buy, - sell)

    def goal(t: str) -> float:
        return stocks[t] * after_total

    def held(t: str) -> float:
        return by[t].value if t in by else 0.0

    warnings = []
    priced = {t for t in stocks if t in by and by[t].price > 0}
    missing = sorted(set(stocks) - priced)
    if missing:
        warnings.append(f"No price for {', '.join(missing)}: left out of the trades.")

    if mode == "full":
        sells = {t: held(t) - goal(t) for t in priced if held(t) > goal(t) + EPS}
        buys = {t: goal(t) - held(t) for t in priced if goal(t) > held(t) + EPS}
        for t, v in sells.items():
            q = v / by[t].unit
            trades[t] = -(int(q + EPS) if whole else q)
        raised = sum(-trades[t] * by[t].unit for t in sells)
        budget = cash_now + new_cash + raised - keep
    else:
        buys = {t: goal(t) - held(t) for t in priced if goal(t) > held(t) + EPS}
        budget = cash_now + new_cash - keep

    want = sum(buys.values())
    scale = min(1.0, max(budget, 0.0) / want) if want > EPS else 0.0
    if want > EPS and budget <= EPS:
        warnings.append("There's no cash above the cash target to buy with: add new money"
                        + (", or buy and sell." if mode == "cash" else "."))
    elif want > EPS and scale < 0.99:              # whole-share rounding of sales alone falls a little short
        warnings.append("Not enough cash to reach every target: buys are scaled down in proportion.")
    spent = 0.0
    for t, v in buys.items():
        q = v * scale / by[t].unit
        q = int(q + EPS) if whole else q
        trades[t] = q
        spent += q * by[t].unit
    if whole and buys:
        left = max(budget, 0.0) - spent
        for _ in range(MAX_TOP_UPS):
            gap = {t: goal(t) - held(t) - trades[t] * by[t].unit for t in buys}
            fits = [t for t in buys if by[t].unit <= left + EPS and gap[t] >= by[t].unit / 2]
            if not fits:
                break
            t = max(fits, key=lambda k: gap[k] / max(goal(k), EPS))
            trades[t] += 1
            left -= by[t].unit
            spent += by[t].unit

    rows = []
    cash_after = cash_now + new_cash
    need: dict[str, float] = {}
    for t in sorted(set(by) | set(stocks)):
        line = by.get(t)
        q = trades.get(t, 0.0)
        value = line.value if line else 0.0
        trade_value = q * line.unit if line else 0.0
        cash_after -= trade_value
        if line and abs(q) > EPS:
            need[line.currency] = need.get(line.currency, 0.0) + q * line.price
        weight = value / total if total > 0 else None
        target = stocks.get(t)
        drift = weight - target if weight is not None and target is not None else None
        rows.append({
            "ticker": t, "currency": line.currency if line else None, "price": line.price if line else None,
            "quantity": line.quantity if line else 0.0, "value": value, "weight": weight, "target": target,
            "drift": drift, "flagged": drift is not None and abs(drift) > band + EPS,
            "trade": q, "tradeValue": trade_value,
            "afterWeight": (value + trade_value) / after_total if after_total > 0 else None,
        })
    cash_target = targets.get(CASH)
    cash_weight = cash_now / total if total > 0 else None
    cash_drift = cash_weight - cash_target if cash_weight is not None and cash_target is not None else None
    # cash each currency needs for its buys: what the currency's cash doesn't cover is to convert
    convert = []
    for currency, local in need.items():
        if currency == base or local <= EPS:
            continue
        fx = next(l.fx for l in lines if l.currency == currency)
        have = cash.get(currency, 0.0) / fx
        if local > have + 0.005:
            convert.append({"currency": currency, "amount": local - max(have, 0.0)})
    allocated = sum(stocks.values()) + (cash_target or 0.0)
    untargeted = sum(r["value"] for r in rows if r["target"] is None) / after_total if after_total > 0 else 0.0
    if allocated + untargeted > 1 + 1e-6:
        warnings.append("Targets plus the holdings without one add up to more than 100%: some targets can't be reached.")
    return {
        "mode": mode, "whole": whole, "band": band, "newCash": new_cash,
        "total": total, "totalAfter": after_total,
        "rows": rows,
        "cash": {"value": cash_now, "weight": cash_weight, "target": cash_target, "drift": cash_drift,
                 "flagged": cash_drift is not None and abs(cash_drift) > band + EPS,
                 "after": cash_after, "afterWeight": cash_after / after_total if after_total > 0 else None},
        "bought": sum(r["tradeValue"] for r in rows if r["trade"] > 0),
        "sold": -sum(r["tradeValue"] for r in rows if r["trade"] < 0),
        "convert": convert,
        "allocated": allocated,
        "flagged": sum(1 for r in rows if r["flagged"]),
        "warnings": warnings,
    }

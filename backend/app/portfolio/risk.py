"""
Portfolio risk, with no database or network access: value at risk, where the risk comes from,
stress tests and position sizing. Everything is in the portfolio's base currency and assumes
today's holdings were held throughout (the usual way to ask "how risky is what I own now?").

  VaR / ES       historical simulation over the last year of daily returns: the loss exceeded on
                 only 5% (or 1%) of days, and the average loss on those days (expected shortfall).
                 10-day figures scale the 1-day ones by the square root of 10, a rough rule that
                 assumes days are independent. A normal-distribution VaR is shown for comparison.
  contribution   each holding's share of the portfolio's volatility (weight times its covariance
                 with the portfolio, over portfolio variance): the shares add up to 100%.
  stress tests   past market falls replayed on today's holdings with their real moves (a holding
                 without prices that far back moves by its beta times the market's move, and is
                 marked as estimated), and simple shocks: the market down 10/20/30% (each holding
                 by its beta) and the US dollar 10% weaker or stronger against the Canadian dollar.
  sizing         fixed-fractional: risk a set share of the portfolio between the entry and a stop
                 (by default twice the 14-day ATR below the entry), capped at a maximum position.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from .engine import CURRENCIES, listing_currency

RISK_DAYS = 252                 # a year of daily returns
MIN_DAYS = 60                   # fewer shared days than this: no VaR
MAX_GAP = 5                     # carry a close forward over at most this many missing days
Z = {0.95: 1.6449, 0.99: 2.3263}
BENCHMARK = {"USD": "SPY", "CAD": "XIU.TO"}


@dataclass(frozen=True)
class Scenario:
    key: str
    label: str
    start: date
    end: date
    note: str


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("q4-2018", "Late-2018 sell-off", date(2018, 9, 20), date(2018, 12, 24),
             "Rate-rise and trade-war fears: the S&P 500 fell about 19%."),
    Scenario("covid-2020", "COVID crash", date(2020, 2, 19), date(2020, 3, 23),
             "The fastest bear market on record: the S&P 500 fell about 34% in five weeks."),
    Scenario("bear-2022", "2022 bear market", date(2022, 1, 3), date(2022, 10, 12),
             "Inflation and rising rates: the S&P 500 fell about 25%, the Nasdaq more."),
    Scenario("aug-2024", "August 2024 unwind", date(2024, 7, 16), date(2024, 8, 5),
             "A yen-funded trade unwound and growth fears rose: a sharp, short drop."),
    Scenario("apr-2025", "April 2025 tariff shock", date(2025, 4, 2), date(2025, 4, 8),
             "US tariff announcements: the S&P 500 fell about 12% in four trading days."),
)
EARLIEST = min(s.start for s in SCENARIOS)


def _rate_series(fx: pd.Series | None, frm: str, to: str, index: pd.DatetimeIndex) -> pd.Series:
    """Units of `to` per unit of `frm` on each day (USD/CAD closes carried forward)."""
    if frm == to or fx is None or fx.empty:
        return pd.Series(1.0, index=index)
    usdcad = fx.reindex(fx.index.union(index)).ffill().bfill().reindex(index)
    return usdcad if frm == "USD" else 1 / usdcad


def base_closes(closes: dict[str, pd.Series], base: str, fx: pd.Series | None) -> pd.DataFrame:
    """Closes in the base currency on the union of trading days, each carried over short gaps."""
    series = {t: s.dropna() for t, s in closes.items() if s is not None and not s.dropna().empty}
    if not series:
        return pd.DataFrame()
    index = pd.DatetimeIndex(sorted(set().union(*(s.index for s in series.values()))))
    out = {}
    for t, s in series.items():
        local = s.reindex(index).ffill(limit=MAX_GAP)
        local[index < s.index[0]] = np.nan
        out[t] = local * _rate_series(fx, listing_currency(t), base, index)
    return pd.DataFrame(out, index=index)


def returns_matrix(closes: dict[str, pd.Series], base: str, fx: pd.Series | None, days: int = RISK_DAYS) -> pd.DataFrame:
    """Daily returns in the base currency over the last `days` days that every holding shares."""
    frame = base_closes(closes, base, fx)
    if frame.empty:
        return frame
    rets = frame.pct_change(fill_method=None).dropna(how="any")
    return rets.tail(days)


def _beta(r: pd.Series, m: pd.Series) -> float | None:
    both = pd.concat([r, m], axis=1).dropna()
    if len(both) < MIN_DAYS or both.iloc[:, 1].var() == 0:
        return None
    return float(both.iloc[:, 0].cov(both.iloc[:, 1]) / both.iloc[:, 1].var())


def betas(closes: dict[str, pd.Series], bench: dict[str, pd.Series]) -> dict[str, float | None]:
    """Each holding's beta, in its own currency, against its market (SPY or the TSX 60) over a year."""
    out = {}
    for t, s in closes.items():
        m = bench.get(BENCHMARK[listing_currency(t)])
        if s is None or m is None or s.empty or m.empty:
            out[t] = None
            continue
        r = s.pct_change(fill_method=None).tail(RISK_DAYS)
        out[t] = _beta(r, m.pct_change(fill_method=None).tail(RISK_DAYS + 10))
    return out


def var_es(returns: pd.Series, value: float) -> dict:
    """1- and 10-day VaR and expected shortfall at 95% and 99%, as positive losses."""
    out = {}
    sd = float(returns.std())
    for level in (0.95, 0.99):
        q = float(returns.quantile(1 - level))
        tail = returns[returns <= q]
        var1 = max(0.0, -q)
        es1 = max(0.0, -float(tail.mean())) if len(tail) else var1
        out[str(int(level * 100))] = {
            "var1d": var1 * value, "var1dPct": var1, "es1d": es1 * value, "es1dPct": es1,
            "var10d": var1 * math.sqrt(10) * value, "var10dPct": var1 * math.sqrt(10),
            "normalVar1d": Z[level] * sd * value, "normalVar1dPct": Z[level] * sd,
            "daysWorse": int((returns < q).sum()),
        }
    return out


def analyze(holdings: list[dict], total: float, cash: dict[str, float], base: str, closes: dict[str, pd.Series],
            fx: pd.Series | None, bench: dict[str, pd.Series]) -> dict:
    """
    holdings: [{ticker, marketValueBase}] valued now; cash: each currency's cash, valued in the
    base currency; closes: local closes per holding (as many as are saved); bench: SPY and XIU.TO.
    """
    held = [h for h in holdings if h.get("marketValueBase")]
    weights = {h["ticker"]: h["marketValueBase"] / total for h in held} if total > 0 else {}
    b = betas({t: closes.get(t) for t in weights}, bench)
    out: dict = {"totalValue": total, "baseCurrency": base, "days": 0, "from": None, "to": None,
                 "var": None, "volatility": None, "beta": None, "benchmark": BENCHMARK[base],
                 "contributions": [], "stress": [], "shocks": shocks(held, cash, base, b)}
    if not weights:
        return out

    rets = returns_matrix({t: closes.get(t) for t in weights}, base, fx)
    if len(rets) >= MIN_DAYS and set(rets.columns) == set(weights):
        w = pd.Series(weights)[rets.columns]
        port = rets @ w                              # cash earns nothing and doesn't move
        cov = rets.cov()
        var_p = float(w @ cov @ w)
        sigma = math.sqrt(var_p) if var_p > 0 else 0.0
        contrib = (cov @ w) * w / var_p if var_p > 0 else w * 0
        vols = rets.std() * math.sqrt(252)
        out.update(days=len(rets), **{"from": rets.index[0].date().isoformat(), "to": rets.index[-1].date().isoformat()},
                   var=var_es(port, total), volatility=sigma * math.sqrt(252))
        m = bench.get(BENCHMARK[base])
        if m is not None and not m.empty:
            m_base = base_closes({BENCHMARK[base]: m}, base, fx).iloc[:, 0].pct_change(fill_method=None)
            out["beta"] = _beta(port, m_base.reindex(port.index))
        out["contributions"] = sorted([
            {"ticker": t, "weight": float(w[t]), "volatility": float(vols[t]), "beta": b.get(t),
             "riskShare": float(contrib[t])} for t in rets.columns], key=lambda r: -r["riskShare"])
    else:
        out["contributions"] = [{"ticker": t, "weight": wt, "volatility": None, "beta": b.get(t), "riskShare": None}
                                for t, wt in sorted(weights.items(), key=lambda kv: -kv[1])]
    out["stress"] = stress(held, cash, base, closes, fx, bench, b)
    return out


COVER_DAYS = 7                  # a close at most this long before each end of a window counts


def _move(s: pd.Series | None, start: date, end: date) -> float | None:
    """Close-to-close change from the last close on or before `start` to the last on or before `end`
    (None unless there are closes close to both)."""
    if s is None or s.empty:
        return None
    s = s.dropna()
    for day in (start, end):
        before = s.index[s.index <= pd.Timestamp(day)]
        if before.empty or (pd.Timestamp(day) - before[-1]).days > COVER_DAYS:
            return None
    a, z = s.asof(pd.Timestamp(start)), s.asof(pd.Timestamp(end))
    return None if pd.isna(a) or pd.isna(z) or a == 0 else float(z / a - 1)


def stress(held: list[dict], cash: dict[str, float], base: str, closes: dict[str, pd.Series], fx: pd.Series | None,
           bench: dict[str, pd.Series], b: dict[str, float | None]) -> list[dict]:
    out = []
    for sc in SCENARIOS:
        fx_move = _move(fx, sc.start, sc.end) if fx is not None else None
        if fx_move is None:
            fx_move = 0.0

        def in_base(local: float, currency: str) -> float:
            """A local-currency change converted with the currency's move over the window."""
            if currency == base:
                return local
            fxr = (1 + fx_move) if currency == "USD" else 1 / (1 + fx_move)    # the currency's move in base terms
            return (1 + local) * fxr - 1

        rows, estimated, pnl = [], 0, 0.0
        for h in held:
            t, cur = h["ticker"], listing_currency(h["ticker"])
            local = _move(closes.get(t), sc.start, sc.end)
            how = "actual"
            if local is None:
                m = _move(bench.get(BENCHMARK[cur]), sc.start, sc.end)
                if m is None:
                    rows.append({"ticker": t, "change": None, "pnl": None, "how": "unknown"})
                    continue
                local, how = (b.get(t) if b.get(t) is not None else 1.0) * m, "estimated"
                estimated += 1
            change = in_base(local, cur)
            rows.append({"ticker": t, "change": change, "pnl": h["marketValueBase"] * change, "how": how})
            pnl += h["marketValueBase"] * change
        for c, amount_base in cash.items():
            if c != base:
                pnl += amount_base * in_base(0.0, c)          # foreign cash moves with the currency
        market = _move(bench.get(BENCHMARK[base]), sc.start, sc.end)
        known = [r for r in rows if r["pnl"] is not None]
        total = sum(h["marketValueBase"] for h in held) + sum(cash.values())
        out.append({
            "key": sc.key, "label": sc.label, "start": sc.start.isoformat(), "end": sc.end.isoformat(), "note": sc.note,
            "pnl": pnl if known else None, "change": (pnl / total) if known and total > 0 else None,
            "market": market, "marketTicker": BENCHMARK[base], "estimated": estimated,
            "unknown": sum(1 for r in rows if r["how"] == "unknown"),
            "worst": min(known, key=lambda r: r["change"]) if known else None,
            "holdings": rows,
        })
    return out


def shocks(held: list[dict], cash: dict[str, float], base: str, b: dict[str, float | None]) -> list[dict]:
    """Instant what-ifs on today's values: market falls (by beta) and the US dollar moving 10%."""
    out = []
    for drop in (-0.10, -0.20, -0.30):
        rows = [{"ticker": h["ticker"], "beta": b.get(h["ticker"]),
                 "pnl": h["marketValueBase"] * drop * (b.get(h["ticker"]) if b.get(h["ticker"]) is not None else 1.0)}
                for h in held]
        out.append({"key": f"market{int(drop * 100)}", "label": f"Markets fall {int(-drop * 100)}%",
                    "help": "Each holding moves by its beta times the fall (1 when its beta isn't known yet).",
                    "pnl": sum(r["pnl"] for r in rows), "holdings": rows})
    for move in (-0.10, 0.10):
        # How the base-currency value of the other currency changes: US dollars held in a CAD
        # portfolio move with the dollar; Canadian dollars in a USD portfolio move the other way.
        factors = {c: (1 + move) if c == "USD" else 1 / (1 + move) for c in CURRENCIES if c != base}
        rows = []
        for h in held:
            cur = listing_currency(h["ticker"])
            if cur != base:
                rows.append({"ticker": h["ticker"], "pnl": h["marketValueBase"] * (factors[cur] - 1)})
        cash_pnl = sum(amount_base * (factors[c] - 1) for c, amount_base in cash.items() if c != base)
        word = "weakens" if move < 0 else "strengthens"
        out.append({"key": f"usd{'-' if move < 0 else '+'}10", "label": f"US dollar {word} 10%",
                    "help": "Against the Canadian dollar, instantly; prices in their own currency don't change.",
                    "pnl": sum(r["pnl"] for r in rows) + cash_pnl, "holdings": rows, "cashPnl": cash_pnl})
    return out


def size(*, total: float, entry: float, stop: float, fx: float, risk_pct: float, max_pct: float,
         cash_base: float | None = None) -> dict:
    """
    Shares to buy so that a fall from `entry` to `stop` (both in the listing currency; fx converts
    to base) loses `risk_pct` of the portfolio, capped so the position is at most `max_pct` of it.
    """
    per_share = (entry - stop) * fx
    if per_share <= 0:
        raise ValueError("The stop must be below the entry price.")
    budget = total * risk_pct / 100
    by_risk = math.floor(budget / per_share + 1e-9)
    by_cap = math.floor(total * max_pct / 100 / (entry * fx) + 1e-9)
    shares, limit = min(by_risk, by_cap), "risk" if by_risk <= by_cap else "cap"
    if cash_base is not None and shares * entry * fx > cash_base:
        shares, limit = max(0, math.floor(cash_base / (entry * fx) + 1e-9)), "cash"
    cost = shares * entry * fx
    return {
        "shares": shares, "limitedBy": limit, "riskBudget": budget, "riskPerShare": per_share,
        "byRisk": by_risk, "byCap": by_cap, "cost": cost, "costPct": cost / total if total > 0 else None,
        "lossAtStop": shares * per_share, "lossAtStopPct": shares * per_share / total if total > 0 else None,
        "stopPct": stop / entry - 1,
    }

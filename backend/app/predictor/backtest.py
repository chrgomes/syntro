"""
Backtest: the Predictor's next-day forecasts used as a trading rule, replayed over past prices.

Each trading day, at the close, the model forecasts tomorrow's return using only what was known
then. If the forecast is above a threshold the rule holds the stock until the next close; below
minus the threshold it holds cash (or, if shorting is on, sells short); in between, cash. It's
compared with simply holding the stock over the same days.

No look-ahead:
- The model is refitted every `refit` trading days on rows strictly before the first day it
  forecasts. A row's target is the next day's return, so the last training row's target is
  already known on the day of the forecast.
- Every feature group is used. The live Predictor drops groups that its factor test finds
  useless, but that test looks at the whole history, so the backtest can't use it.
- News sentiment is left out: it only covers recent months.

Costs: each change of position pays `cost_bps` basis points of the amount traded (spread and
commission). Cash can earn `cash_rate` a year. Prices are dividend-adjusted closes, so holding
includes dividends.

Is it better than luck? The same days in the market are shuffled at random many times; the share
of shuffles that did at least as well (before costs) is how often luck alone would match it.

No database or network access here.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .engine import build_features, make_models

TRADING_DAYS = 252
MIN_TRAIN = 500              # rows of history the first fit needs (about two years)
SHUFFLES = 1000
MAX_POINTS = 400             # equity curve points sent to the browser
MODELS = ("Ridge regression", "Gradient boosting")


@dataclass(frozen=True)
class Rules:
    model: str = "Ridge regression"
    years: int = 3                   # length of the test period
    threshold: float = 0.0           # forecast return needed to trade, e.g. 0.001 = 0.1%
    short: bool = False
    cost_bps: float = 5.0            # per side, in basis points of the amount traded
    cash_rate: float = 0.0           # yearly, e.g. 0.03
    refit: int = 21                  # trading days between refits


def _features(stock: pd.DataFrame, market: pd.DataFrame | None) -> tuple[pd.DataFrame, list[str]]:
    stock = stock.drop(columns=["Sentiment"], errors="ignore")
    features, groups = build_features(stock, market[["Close"]] if market is not None else None)
    cols = [c for g in groups.values() for c in g]
    labelled = features.dropna(subset=cols + ["target"])
    return labelled, cols


Progress = Callable[[int, int], None]        # (fits done, fits in all)


def fits_needed(rows: int, rules: Rules) -> int:
    return -(-min(rows, rules.years * TRADING_DAYS) // rules.refit)


def predictions(labelled: pd.DataFrame, cols: list[str], start: int, rules: Rules,
                progress: Progress | None = None) -> np.ndarray:
    """Out-of-sample forecast returns for rows start.. of `labelled`, refitting every `rules.refit` rows."""
    X, y = labelled[cols].values, labelled["target"].values
    out = np.empty(len(labelled) - start)
    blocks = range(start, len(labelled), rules.refit)
    for n, block in enumerate(blocks):
        if progress:
            progress(n, len(blocks))
        end = min(block + rules.refit, len(labelled))
        model = make_models([rules.model])[rules.model]
        model.fit(X[:block], y[:block])
        out[block - start:end - start] = model.predict(X[block:end])
    if progress:
        progress(len(blocks), len(blocks))
    return out


def positions(pred: np.ndarray, threshold: float, short: bool) -> np.ndarray:
    pos = np.where(pred > threshold, 1.0, 0.0)
    if short:
        pos = np.where(pred < -threshold, -1.0, pos)
    return pos


def daily_returns(pos: np.ndarray, ret: np.ndarray, rules: Rules) -> np.ndarray:
    """Close-to-close returns of the rule: position times the next day's return, less trading costs,
    plus interest on cash not in the stock."""
    changes = np.abs(np.diff(np.concatenate([[0.0], pos])))
    cash = (1 - np.abs(pos)) * rules.cash_rate / TRADING_DAYS
    return pos * ret + cash - changes * rules.cost_bps / 10_000


def stats(r: np.ndarray) -> dict:
    growth = np.cumprod(1 + r)
    years = len(r) / TRADING_DAYS
    total = float(growth[-1] - 1)
    peak = np.maximum.accumulate(np.concatenate([[1.0], growth]))[1:]
    sd = float(np.std(r, ddof=1)) if len(r) > 1 else 0.0
    return {
        "totalReturn": total,
        "cagr": float(growth[-1] ** (1 / years) - 1) if years > 0 and growth[-1] > 0 else None,
        "volatility": float(sd * np.sqrt(TRADING_DAYS)),
        "sharpe": float(np.mean(r) / sd * np.sqrt(TRADING_DAYS)) if sd > 0 else None,
        "maxDrawdown": float(np.min(growth / peak - 1)),
    }


def luck(pos: np.ndarray, ret: np.ndarray, seed: int = 0) -> dict:
    """How often random timing with the same days long, short and out matches the rule, before costs."""
    actual = float(np.sum(np.log1p(pos * ret)))
    rng = np.random.default_rng(seed)
    shuffled = np.array([np.sum(np.log1p(rng.permutation(pos) * ret)) for _ in range(SHUFFLES)])
    share = float(np.mean(shuffled >= actual - 1e-12))
    return {"shuffles": SHUFFLES, "pValue": share, "median": float(np.expm1(np.median(shuffled))),
            "actual": float(np.expm1(actual)), "betterThanLuck": share < 0.05}


def _yearly(days: pd.DatetimeIndex, strat: np.ndarray, hold: np.ndarray) -> list[dict]:
    frame = pd.DataFrame({"s": strat, "h": hold}, index=days)
    out = []
    for year, g in frame.groupby(frame.index.year):
        out.append({"year": int(year), "days": int(len(g)), "strategy": float(np.prod(1 + g["s"]) - 1),
                    "hold": float(np.prod(1 + g["h"]) - 1)})
    return out


def _curve(days: pd.DatetimeIndex, strat: np.ndarray, hold: np.ndarray) -> list[dict]:
    gs, gh = np.cumprod(1 + strat), np.cumprod(1 + hold)
    step = max(1, int(np.ceil(len(days) / MAX_POINTS)))
    idx = list(range(0, len(days), step))
    if idx[-1] != len(days) - 1:
        idx.append(len(days) - 1)
    return [{"date": days[i].strftime("%Y-%m-%d"), "strategy": float(gs[i]), "hold": float(gh[i])} for i in idx]


def verdict(strategy: dict, hold: dict, luck_test: dict, exposure: float) -> dict:
    beat = (strategy["totalReturn"] > hold["totalReturn"])
    safer = strategy["maxDrawdown"] > hold["maxDrawdown"] + 0.05
    if exposure == 0:
        return {"tone": "bad", "text": "The rule never traded: every forecast was inside the threshold. Lower it."}
    if luck_test["betterThanLuck"] and beat:
        return {"tone": "good", "text": "The rule beat holding the stock after costs, and random timing rarely did as "
                                        "well. Promising, but one stock and one period prove little: test others."}
    if luck_test["betterThanLuck"]:
        return {"tone": "warn", "text": "Its timing was better than luck, but it still made less than holding the stock "
                                        "after costs" + (", though with smaller falls." if safer else ".")}
    if beat:
        return {"tone": "warn", "text": "It made more than holding the stock, but random timing with the same days in "
                                        "the market often did as well: this can't be told apart from luck."}
    return {"tone": "bad", "text": "It made less than holding the stock, and its timing was no better than luck. "
                                   "The forecasts carry no tradable edge here."}


def run(stock: pd.DataFrame, market: pd.DataFrame | None, rules: Rules, progress: Progress | None = None) -> dict:
    """Raises ValueError when there isn't enough history."""
    if rules.model not in MODELS:
        raise ValueError(f"Unknown model: {rules.model}.")
    labelled, cols = _features(stock, market)
    test_rows = rules.years * TRADING_DAYS
    start = len(labelled) - test_rows
    if start < MIN_TRAIN:
        have = max(0, len(labelled) - MIN_TRAIN) // TRADING_DAYS
        raise ValueError(f"Not enough history for a {rules.years}-year test: it needs about two years to learn from "
                         f"first. " + (f"Try {have} year{'s' if have != 1 else ''}." if have else "This stock is too new."))

    pred = predictions(labelled, cols, start, rules, progress)
    test = labelled.iloc[start:]
    ret = test["target"].values
    # Each row is the day the forecast is made; the return is earned by the next close
    days = labelled.index[start + 1:].append(pd.DatetimeIndex([test.index[-1] + pd.offsets.BDay(1)]))

    pos = positions(pred, rules.threshold, rules.short)
    strat = daily_returns(pos, ret, rules)
    hold = ret.copy()
    hold[0] -= rules.cost_bps / 10_000          # buying in
    luck_test = luck(pos, ret)
    exposure = float(np.mean(pos != 0))

    in_market = pos != 0
    s, h = stats(strat), stats(hold)
    s.update({
        "exposure": exposure,
        "longShare": float(np.mean(pos > 0)),
        "shortShare": float(np.mean(pos < 0)),
        "trades": int(np.sum(np.abs(np.diff(np.concatenate([[0.0], pos]))) > 0)),
        "dayWinRate": float(np.mean(pos[in_market] * ret[in_market] > 0)) if in_market.any() else None,
        "costs": float(np.sum(np.abs(np.diff(np.concatenate([[0.0], pos])))) * rules.cost_bps / 10_000),
    })
    return {
        "rules": {"model": rules.model, "years": rules.years, "threshold": rules.threshold, "short": rules.short,
                  "costBps": rules.cost_bps, "cashRate": rules.cash_rate, "refit": rules.refit},
        "start": days[0].strftime("%Y-%m-%d"),
        "end": days[-1].strftime("%Y-%m-%d"),
        "days": int(len(ret)),
        "trainRows": int(start),
        "features": len(cols),
        "direction": float(np.mean(np.sign(pred) == np.sign(ret))),
        "strategy": s,
        "hold": h,
        "luck": luck_test,
        "verdict": verdict(s, h, luck_test, exposure),
        "yearly": _yearly(days, strat, hold),
        "curve": _curve(days, strat, hold),
    }


def saved_runs(runs: list) -> dict | None:
    """
    The saved live forecasts (first run per stock, day and model version, with a real close) as
    one-day trades: long when the forecast was up, out when down or flat. Against holding on the
    same days. Returns None when there are none.
    """
    rows = []
    for r in runs:
        if r.actual_close is None or not r.last_close:
            continue
        move = r.actual_close / r.last_close - 1
        pos = 1.0 if r.direction == "up" else 0.0
        rows.append({"day": r.next_date, "ticker": r.ticker, "move": move, "pos": pos})
    if not rows:
        return None
    taken = [x for x in rows if x["pos"]]
    return {
        "forecasts": len(rows),
        "taken": len(taken),
        # Average one-day return per forecast: following the call (out on down days) vs always holding
        "strategy": float(np.mean([x["pos"] * x["move"] for x in rows])),
        "hold": float(np.mean([x["move"] for x in rows])),
        "averageTaken": float(np.mean([x["move"] for x in taken])) if taken else None,
        "averageSkipped": float(np.mean([x["move"] for x in rows if not x["pos"]])) if len(taken) < len(rows) else None,
        "first": min(x["day"] for x in rows).isoformat(),
        "last": max(x["day"] for x in rows).isoformat(),
    }

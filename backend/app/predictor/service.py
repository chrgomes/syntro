"""
Glue between the prediction engine and storage: picks the headline forecast from a
result, builds the stored-run fields, and scores a forecast once the real close is known.
Kept free of database and web imports so it's easy to test.
"""
from __future__ import annotations

import math

from datetime import date

import pandas as pd

REVIEW_STATUSES = ("pending", "reviewed", "dismissed")


def best_model(result: dict) -> dict:
    """The non-baseline model with the lowest walk-forward error."""
    models = [m for m in result["walkForward"] if m["direction"] is not None]
    return min(models, key=lambda m: m["mae"])


def headline_forecast(result: dict) -> dict:
    name = best_model(result)["model"]
    return next(f for f in result["forecast"]["models"] if f["model"] == name)


def verdict_tone(result: dict) -> str:
    v = result["verdict"]
    if v["holdoutConfirmed"]:
        return "good"
    return "warn" if v["beatsNaive"] else "bad"


def direction_confidence(last_close: float, forecast: float, low: float, high: float,
                         range_z: float) -> tuple[str, float]:
    """
    Which way the forecast calls the price, and the chance that call is right (0.5 to 1),
    read off the forecast's own range: a normal spread centred on the forecast price with
    sd = (high - low) / (2 * range_z). Migration 0005 keeps a copy of this rule.
    """
    move = forecast - last_close
    direction = "up" if move > 0 else "down" if move < 0 else "flat"
    sd = (high - low) / (2 * range_z) if range_z else 0
    if direction == "flat" or sd <= 0:
        return direction, 0.5
    return direction, 0.5 * (1 + math.erf(abs(move) / sd / math.sqrt(2)))


def run_fields(result: dict, label: str, range_z: float) -> dict:
    """Column values for a PredictionRun row."""
    f = headline_forecast(result)
    last_close = float(result["forecast"]["lastClose"])
    direction, confidence = direction_confidence(last_close, float(f["price"]), float(f["low"]),
                                                 float(f["high"]), range_z)
    return {
        "source": result["source"],
        "ticker": result.get("ticker"),
        "market": result.get("market"),
        "label": label[:200],
        "last_date": date.fromisoformat(result["forecast"]["lastDate"]),
        "next_date": date.fromisoformat(result["forecast"]["nextDate"]),
        "last_close": float(result["forecast"]["lastClose"]),
        "model": f["model"],
        "forecast_price": float(f["price"]),
        "forecast_low": float(f["low"]),
        "forecast_high": float(f["high"]),
        "direction": direction,
        "confidence": confidence,
        "verdict": verdict_tone(result),
        "holdout_confirmed": bool(result["verdict"]["holdoutConfirmed"]),
        "result": result,
    }


def score(last_close: float, forecast: float, low: float, high: float, actual: float | None) -> dict | None:
    """
    How the forecast did against the real close:
      error         forecast vs actual, as a fraction of actual
      naiveError    'no change' guess vs actual (the baseline to beat)
      beatNaive     forecast was closer than the no-change guess
      directionHit  called up/down correctly
      inRange       actual landed inside the 95% range
    """
    if actual is None or actual <= 0:
        return None
    err = forecast / actual - 1
    naive = last_close / actual - 1
    moved = actual - last_close
    called = forecast - last_close
    return {
        "error": err,
        "naiveError": naive,
        "beatNaive": abs(err) < abs(naive),
        "directionHit": (moved > 0 and called > 0) or (moved < 0 and called < 0),
        "inRange": low <= actual <= high,
    }


def close_on_or_after(history: pd.DataFrame, target: date) -> float | None:
    """First available close on or after `target` (handles holidays), or None if not out yet."""
    if history is None or history.empty:
        return None
    later = history.loc[history.index >= pd.Timestamp(target), "Close"].dropna()
    return float(later.iloc[0]) if len(later) else None


def summarize_scores(runs: list[dict]) -> dict:
    """Track record across scored runs."""
    scored = [r["score"] for r in runs if r.get("score")]
    n = len(scored)
    if not n:
        return {"scored": 0}
    return {
        "scored": n,
        "beatNaive": sum(s["beatNaive"] for s in scored) / n,
        "directionHit": sum(s["directionHit"] for s in scored) / n,
        "inRange": sum(s["inRange"] for s in scored) / n,
        "meanAbsError": sum(abs(s["error"]) for s in scored) / n,
        "meanAbsNaiveError": sum(abs(s["naiveError"]) for s in scored) / n,
    }

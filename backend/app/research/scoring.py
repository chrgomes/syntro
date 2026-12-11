"""
Opportunity scores: a 0-100 summary of how each watched stock's recent behaviour lines up with a
few well-known factors. A research aid for ranking what to look at, not a buy or sell signal.

Each factor turns one number into 0-100 on a fixed straight line between two anchors (clipped at
both ends), so a score means the same thing whatever else is on the watchlist:

  trend       last close vs its 200-day average          -15% -> 0,  +15% -> 100
  momentum    12-month return                             -30% -> 0,  +50% -> 100
  quality     Sharpe ratio over the past year             -0.5 -> 0,  2.0 -> 100
  calm        3-month volatility (lower is better)         60% -> 0,  15% -> 100
  resilience  worst fall from a peak in the past year     -50% -> 0,  -5% -> 100
  forecast    latest next-day call, signed by direction:   down and 75% sure -> 0, up and 75% sure -> 100

The score is the weighted average of the factors that have data (weights are the admin's, 0-100,
renormalized over what's available); with fewer than 3 factors there is no score. The forecast
factor counts only once the Performance Lab finds the current model calls direction better than
a coin flip: until then it is shown but carries no weight.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import PredictionRun, PriceBar, ScoreSettings, ScoreSnapshot
from ..predictor import lab
from ..predictor.adapter import ensure_version, get_predictor
from .quant import risk_metrics
from .stats import market_stats

MIN_FACTORS = 3
SMA_DAYS = 200
STRONG, WEAK = 70, 40


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    help: str
    lo: float            # value scoring 0
    hi: float            # value scoring 100 (lo > hi when lower is better)
    weight: int          # default weight
    unit: str            # pct | ratio | signed


FACTORS: tuple[Factor, ...] = (
    Factor("trend", "Trend", "Last close against its 200-day average: above it, the long-run trend is up.",
           -0.15, 0.15, 20, "pct"),
    Factor("momentum", "Momentum", "12-month return: stocks that have risen tend to keep rising for a while.",
           -0.30, 0.50, 20, "pct"),
    Factor("quality", "Risk-adjusted return", "Sharpe ratio over the past year: return for each unit of swing.",
           -0.5, 2.0, 20, "ratio"),
    Factor("calm", "Calm", "3-month volatility, lower is better: big swings make any position harder to hold.",
           0.60, 0.15, 15, "pct"),
    Factor("resilience", "Resilience", "Worst fall from a peak in the past year, smaller is better.",
           -0.50, -0.05, 15, "pct"),
    Factor("forecast", "Forecast", "The Predictor's latest next-day call, by direction and confidence. "
           "Counts only once the Performance Lab shows the model beats a coin flip.",
           -0.25, 0.25, 10, "signed"),
)
FACTOR_KEYS = tuple(f.key for f in FACTORS)
DEFAULT_WEIGHTS = {f.key: f.weight for f in FACTORS}


def scale(value: float, lo: float, hi: float) -> float:
    return max(0.0, min(100.0, 100 * (value - lo) / (hi - lo)))


def band(score: float | None) -> str | None:
    if score is None:
        return None
    return "strong" if score >= STRONG else "weak" if score < WEAK else "mixed"


# ---------- weights ----------
def get_weights(db: Session) -> dict[str, int]:
    row = db.get(ScoreSettings, 1)
    stored = row.weights if row else {}
    return {k: int(stored.get(k, DEFAULT_WEIGHTS[k])) for k in FACTOR_KEYS}


def set_weights(db: Session, weights: dict[str, int]) -> dict[str, int]:
    clean = {k: int(weights.get(k, DEFAULT_WEIGHTS[k])) for k in FACTOR_KEYS}
    row = db.get(ScoreSettings, 1)
    if row is None:
        db.add(ScoreSettings(id=1, weights=clean))
    else:
        row.weights = clean
    db.commit()
    return clean


# ---------- inputs ----------
def _trend(db: Session, tickers: list[str]) -> dict[str, float]:
    since = date.today() - timedelta(days=int(SMA_DAYS * 7 / 5) + 60)
    rows = db.execute(select(PriceBar.ticker, PriceBar.day, PriceBar.close)
                      .where(PriceBar.ticker.in_(tickers), PriceBar.day >= since)
                      .order_by(PriceBar.ticker, PriceBar.day)).all()
    frame = pd.DataFrame(rows, columns=["ticker", "day", "close"])
    out = {}
    for t, g in frame.groupby("ticker"):
        closes = g["close"].astype(float)
        if len(closes) >= SMA_DAYS:
            out[t] = float(closes.iloc[-1] / closes.tail(SMA_DAYS).mean() - 1)
    return out


def forecast_edge(db: Session) -> dict:
    """Whether the current model has shown an edge on direction in the Performance Lab."""
    version = ensure_version(db, get_predictor())
    runs = db.scalars(select(PredictionRun).where(PredictionRun.model_version_id == version.id)).all()
    report = lab.report(runs)
    a = report["assessment"]
    on = bool(a.get("enough") and a.get("direction") == "better")
    if on:
        reason = "The Performance Lab shows this model calls direction better than a coin flip."
    elif not a.get("enough"):
        reason = f"Off until the Performance Lab has {lab.MIN_TO_JUDGE} scored forecasts ({report['counts']['scored']} so far)."
    else:
        reason = "Off: the Performance Lab doesn't show this model calling direction better than a coin flip."
    return {"on": on, "reason": reason, "versionId": version.id}


def _forecasts(db: Session, tickers: list[str], last_days: dict[str, date], version_id: int) -> dict[str, dict]:
    """Latest forecast per ticker made from its last saved close by the current model."""
    out = {}
    rows = db.scalars(select(PredictionRun).where(PredictionRun.ticker.in_(tickers),
                                                  PredictionRun.model_version_id == version_id)
                      .order_by(PredictionRun.created_at.desc(), PredictionRun.id.desc()))
    for run in rows:
        if run.ticker in out or run.last_date != last_days.get(run.ticker):
            continue
        sign = 1 if run.direction == "up" else -1 if run.direction == "down" else 0
        out[run.ticker] = {"value": sign * (run.confidence - 0.5), "runId": run.id,
                           "direction": run.direction, "confidence": run.confidence}
    return out


# ---------- scores ----------
def compute(db: Session, tickers: list[str], weights: dict[str, int] | None = None) -> dict:
    tickers = list(dict.fromkeys(tickers))
    weights = weights or get_weights(db)
    edge = forecast_edge(db)
    stats = {s["ticker"]: s for s in market_stats(db, tickers, correlation=False)["stats"]} if tickers else {}
    risk = risk_metrics(db, tickers, None) if tickers else {}
    trend = _trend(db, tickers) if tickers else {}
    last_days = {t: date.fromisoformat(s["lastDay"]) for t, s in stats.items()}
    forecasts = _forecasts(db, tickers, last_days, edge["versionId"]) if tickers else {}

    rows = []
    for t in tickers:
        s = stats.get(t)
        raw = {
            "trend": trend.get(t),
            "momentum": s["returns"]["1y"] if s else None,
            "quality": (risk.get(t) or {}).get("sharpe1y"),
            "calm": s["volatility3m"] if s else None,
            "resilience": s["maxDrawdown1y"] if s else None,
            "forecast": forecasts[t]["value"] if t in forecasts else None,
        }
        factors, total_w, total = [], 0.0, 0.0
        for f in FACTORS:
            v = raw[f.key]
            w = weights[f.key] if (f.key != "forecast" or edge["on"]) else 0
            fs = scale(v, f.lo, f.hi) if v is not None else None
            if fs is not None and w > 0:
                total_w += w
                total += w * fs
            factors.append({"key": f.key, "value": v, "score": fs, "weight": w})
        counted = sum(1 for x in factors if x["score"] is not None and x["weight"] > 0)
        score = total / total_w if total_w and counted >= MIN_FACTORS else None
        for x in factors:              # each factor's share of the final score, in points
            x["points"] = (x["weight"] * x["score"] / total_w) if score is not None and x["score"] is not None and x["weight"] else None
        rows.append({
            "ticker": t, "score": score, "band": band(score), "factorsCounted": counted,
            "lastDay": s["lastDay"] if s else None, "lastClose": s["lastClose"] if s else None,
            "factors": factors, "forecast": forecasts.get(t),
        })
    return {
        "factors": [{"key": f.key, "label": f.label, "help": f.help, "lo": f.lo, "hi": f.hi, "unit": f.unit,
                     "defaultWeight": f.weight} for f in FACTORS],
        "weights": weights, "forecastFactor": {"on": edge["on"], "reason": edge["reason"]},
        "bands": {"strong": STRONG, "weak": WEAK}, "minFactors": MIN_FACTORS,
        "scores": rows,
    }


def snapshot(db: Session, result: dict) -> int:
    """Saves each score as the day's snapshot unless that stock already has one. Returns how many."""
    added = 0
    for row in result["scores"]:
        if row["score"] is None or not row["lastDay"]:
            continue
        day = date.fromisoformat(row["lastDay"])
        if db.scalar(select(ScoreSnapshot.id).where(ScoreSnapshot.ticker == row["ticker"], ScoreSnapshot.day == day)):
            continue
        db.add(ScoreSnapshot(ticker=row["ticker"], day=day, score=row["score"], close=row["lastClose"],
                             factors={f["key"]: {"value": f["value"], "score": f["score"], "weight": f["weight"]}
                                      for f in row["factors"]},
                             weights=result["weights"]))
        try:
            db.commit()
            added += 1
        except IntegrityError:         # another request saved it first
            db.rollback()
    return added

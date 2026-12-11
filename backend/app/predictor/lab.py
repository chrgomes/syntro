"""
Prediction Performance Lab: how saved forecasts did against the real closes.

Every scored run counts, archived ones included (the record is permanent). When the same
stock, day and model version was forecast more than once, only the first run counts, so
re-running until a forecast looks right can't improve the record.

  direction   share of forecasts that called the move right, with a 95% Wilson interval,
              against a coin flip and against "always up" over the same days
  error       average miss as a share of the real close, against the "no change" guess;
              skill = 1 - error / no-change error (above 0 beats it)
  range       share of real closes inside the 95% range (about 95% when ranges are honest)
  bias        average signed miss (above 0: forecasts ran high)
  timeline    the running direction hit rate, forecast by forecast, with its interval
  calibration hit rate by stated confidence: a 60% call should be right about 60% of the time
  breakdowns  by stock, model version, headline model, walk-forward verdict and month
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date

from ..models import PredictionRun
from . import service

MIN_TO_JUDGE = 20            # fewer scored forecasts than this: too early to say anything
Z95 = 1.959964
CONFIDENCE_BINS = ((0.5, 0.55), (0.55, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.0001))


def wilson(hits: int, n: int) -> tuple[float, float] | None:
    """95% Wilson score interval for a proportion; sound for small samples, unlike +/- 2 se."""
    if n == 0:
        return None
    p = hits / n
    denom = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / denom
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _key(run: PredictionRun) -> tuple:
    return (run.ticker or run.label, run.market, run.next_date, run.model_version_id)


def first_runs(runs: list[PredictionRun]) -> tuple[list[PredictionRun], int]:
    """The first run for each stock, day and model version; and how many repeats were skipped."""
    seen: dict[tuple, PredictionRun] = {}
    for run in sorted(runs, key=lambda r: (r.created_at, r.id)):
        seen.setdefault(_key(run), run)
    kept = list(seen.values())
    return kept, len(runs) - len(kept)


def _scored(run: PredictionRun) -> dict | None:
    s = service.score(run.last_close, run.forecast_price, run.forecast_low, run.forecast_high, run.actual_close)
    if s is None:
        return None
    return {**s, "up": run.actual_close > run.last_close, "confidence": run.confidence}


def _rate(hits: int, n: int) -> dict:
    ci = wilson(hits, n)
    return {"rate": hits / n if n else None, "low": ci[0] if ci else None, "high": ci[1] if ci else None}


def summarize(scores: list[dict]) -> dict:
    n = len(scores)
    if not n:
        return {"scored": 0}
    hits = sum(s["directionHit"] for s in scores)
    mae = sum(abs(s["error"]) for s in scores) / n
    naive = sum(abs(s["naiveError"]) for s in scores) / n
    return {
        "scored": n,
        "direction": _rate(hits, n),
        "alwaysUp": sum(s["up"] for s in scores) / n,
        "beatNaive": _rate(sum(s["beatNaive"] for s in scores), n),
        "inRange": _rate(sum(s["inRange"] for s in scores), n),
        "meanAbsError": mae,
        "meanAbsNaiveError": naive,
        "skill": 1 - mae / naive if naive > 0 else None,
        "bias": sum(s["error"] for s in scores) / n,
        "meanConfidence": sum(s["confidence"] for s in scores) / n,
    }


def assess(summary: dict) -> dict:
    """Plain verdicts, only where the sample can support one."""
    n = summary.get("scored", 0)
    if n < MIN_TO_JUDGE:
        return {"enough": False, "needed": MIN_TO_JUDGE - n}
    d, b, r = summary["direction"], summary["beatNaive"], summary["inRange"]
    direction = "better" if d["low"] > 0.5 else "worse" if d["high"] < 0.5 else "unclear"
    if b["low"] > 0.5 and (summary["skill"] or 0) > 0:
        error = "better"
    elif b["high"] < 0.5 and (summary["skill"] or 0) < 0:
        error = "worse"
    else:
        error = "unclear"
    ranges = "too narrow" if r["high"] < 0.95 else "too wide" if r["low"] > 0.95 else "about right"
    return {"enough": True, "direction": direction, "error": error, "ranges": ranges}


def _calibration(scores: list[dict]) -> list[dict]:
    out = []
    for lo, hi in CONFIDENCE_BINS:
        inside = [s for s in scores if lo <= s["confidence"] < hi]
        n = len(inside)
        out.append({
            "from": lo, "to": min(hi, 1.0), "scored": n,
            "meanConfidence": sum(s["confidence"] for s in inside) / n if n else None,
            **{f"hit{k.title()}": v for k, v in _rate(sum(s["directionHit"] for s in inside), n).items()},
        })
    return out


def _groups(pairs: list[tuple[PredictionRun, dict]], key, label=None, order="count") -> list[dict]:
    buckets: dict = defaultdict(list)
    for run, s in pairs:
        buckets[key(run)].append(s)
    rows = [{"key": k, "label": label(k) if label else str(k), **summarize(v)} for k, v in buckets.items()]
    if order == "key":
        return sorted(rows, key=lambda r: r["key"])
    return sorted(rows, key=lambda r: (-r["scored"], r["label"]))


def _timeline(pairs: list[tuple[PredictionRun, dict]]) -> list[dict]:
    """Running direction hit rate, forecast by forecast in date order, with its 95% interval."""
    out, hits = [], 0
    ordered = sorted(pairs, key=lambda p: (p[0].next_date, p[0].created_at, p[0].id))
    for n, (run, s) in enumerate(ordered, start=1):
        hits += s["directionHit"]
        low, high = wilson(hits, n)
        out.append({"date": run.next_date.isoformat(), "ticker": run.ticker or run.label, "hit": s["directionHit"],
                    "n": n, "rate": hits / n, "low": low, "high": high})
    return out


VERDICT_LABEL = {"good": "Edge confirmed", "warn": "Weak edge", "bad": "No edge"}


def report(runs: list[PredictionRun], today: date | None = None) -> dict:
    today = today or date.today()
    kept, repeats = first_runs(runs)
    pairs = [(r, s) for r in kept if (s := _scored(r)) is not None]
    scores = [s for _, s in pairs]
    unscored = [r for r in kept if r.actual_close is None]
    summary = summarize(scores)
    versions = {r.model_version_id: f"{r.model_version.name} v{r.model_version.version}" for r in kept}
    return {
        "counts": {
            "runs": len(runs),
            "repeatsSkipped": repeats,
            "scored": len(scores),
            "awaitingClose": sum(1 for r in unscored if r.source == "live" and r.next_date < today),
            "upcoming": sum(1 for r in unscored if r.source == "live" and r.next_date >= today),
            "uploads": sum(1 for r in unscored if r.source != "live"),
        },
        "summary": summary,
        "assessment": assess(summary),
        "calibration": _calibration(scores),
        "timeline": _timeline(pairs),
        "byTicker": _groups(pairs, lambda r: r.ticker or r.label),
        "byModelVersion": _groups(pairs, lambda r: r.model_version_id, lambda k: versions.get(k, str(k))),
        "byModel": _groups(pairs, lambda r: r.model),
        "byVerdict": _groups(pairs, lambda r: r.verdict, lambda k: VERDICT_LABEL.get(k, k)),
        "byMonth": _groups(pairs, lambda r: r.next_date.strftime("%Y-%m"), order="key"),
        "minToJudge": MIN_TO_JUDGE,
    }

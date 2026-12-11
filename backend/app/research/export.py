"""
Research export: saved prices, forecasts, model versions, the watchlist and opportunity-score
snapshots as Parquet files,
written with DuckDB. Parquet is compact and typed, and DuckDB, pandas, Polars, Excel Power
Query and most data tools read it directly. It also works as a portable backup of the
research data (it is not a full database backup: use mysqldump for that).

From the admin Market page ("Export research data"), or on the command line:

    python -m app.research.export                   # writes ./syntro-research-YYYY-MM-DD/
    python -m app.research.export --out D:/backups  # writes D:/backups/syntro-research-YYYY-MM-DD/
"""
from __future__ import annotations

import argparse
import io
import json
import tempfile
import zipfile
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ModelVersion, PredictionRun, PriceBar, ScoreSnapshot, WatchlistItem

README = """SYNTRO research export ({day})

Files (Parquet, zstd-compressed):
  price_bars.parquet       daily adjusted prices saved by the market data adapter
  prediction_runs.parquet  every saved forecast, archived ones included; result_json is the
                           full dashboard payload as JSON text
  model_versions.parquet   model versions with their settings (settings_json)
  watchlist.parquet        stocks on the market dashboard watchlist
  score_snapshots.parquet  each stock's opportunity score as first computed on a day, with one
                           <factor>_score column per factor and the weights used (weights_json)
A table with no rows yet has no file.

Open with DuckDB (https://duckdb.org), for example:
  duckdb -c "SELECT ticker, count(*) AS days, min(day), max(day) FROM 'price_bars.parquet' GROUP BY ticker"
  duckdb -c "SELECT model_version, count(*), avg(abs(forecast_price / actual_close - 1)) AS mean_abs_error
             FROM 'prediction_runs.parquet' WHERE actual_close IS NOT NULL GROUP BY model_version"

Or with pandas:  pandas.read_parquet("price_bars.parquet")

Research data only: not investment advice.
"""


def _frames(db: Session) -> dict[str, pd.DataFrame]:
    bars = pd.DataFrame(
        db.execute(select(PriceBar.ticker, PriceBar.day, PriceBar.open, PriceBar.high, PriceBar.low,
                          PriceBar.close, PriceBar.volume, PriceBar.source, PriceBar.fetched_at)
                   .order_by(PriceBar.ticker, PriceBar.day)).all(),
        columns=["ticker", "day", "open", "high", "low", "close", "volume", "source", "fetched_at"],
    )
    versions = {v.id: v for v in db.scalars(select(ModelVersion))}
    runs = pd.DataFrame([{
        "id": r.id, "created_at": r.created_at, "source": r.source, "ticker": r.ticker, "market": r.market,
        "label": r.label, "model_version": f"{versions[r.model_version_id].name} {versions[r.model_version_id].version}",
        "model_version_id": r.model_version_id, "model": r.model, "last_date": r.last_date,
        "next_date": r.next_date, "last_close": r.last_close, "forecast_price": r.forecast_price,
        "forecast_low": r.forecast_low, "forecast_high": r.forecast_high, "direction": r.direction,
        "confidence": r.confidence, "verdict": r.verdict,
        "holdout_confirmed": r.holdout_confirmed, "review_status": r.review_status, "notes": r.notes,
        "actual_close": r.actual_close, "actual_checked_at": r.actual_checked_at, "archived_at": r.archived_at,
        "result_json": json.dumps(r.result),
    } for r in db.scalars(select(PredictionRun).order_by(PredictionRun.id))])
    model_versions = pd.DataFrame([{
        "id": v.id, "name": v.name, "version": v.version, "description": v.description,
        "settings_json": json.dumps(v.settings, sort_keys=True), "fingerprint": v.fingerprint,
        "created_at": v.created_at,
    } for v in versions.values()])
    watchlist = pd.DataFrame([{"ticker": w.ticker, "note": w.note, "added_at": w.added_at}
                              for w in db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at))])
    snapshots = pd.DataFrame([{
        "ticker": sn.ticker, "day": sn.day, "score": sn.score, "close": sn.close,
        **{f"{k}_score": (v or {}).get("score") for k, v in sorted(sn.factors.items())},
        "weights_json": json.dumps(sn.weights, sort_keys=True), "created_at": sn.created_at,
    } for sn in db.scalars(select(ScoreSnapshot).order_by(ScoreSnapshot.day, ScoreSnapshot.ticker))])
    return {"price_bars": bars, "prediction_runs": runs, "model_versions": model_versions, "watchlist": watchlist,
            "score_snapshots": snapshots}


# Date-only columns: written as Parquet DATE rather than timestamps
DATE_COLUMNS = {"price_bars": ["day"], "prediction_runs": ["last_date", "next_date"], "score_snapshots": ["day"]}


def write_parquet(db: Session, folder: Path) -> list[Path]:
    """Writes one Parquet file per table, plus README.txt, into `folder`. Returns the paths."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    con = duckdb.connect()
    try:
        for name, frame in _frames(db).items():
            path = folder / f"{name}.parquet"
            if frame.empty:
                continue
            con.register("frame", frame)
            dates = DATE_COLUMNS.get(name, [])
            cols = ", ".join(f'CAST("{c}" AS DATE) AS "{c}"' if c in dates else f'"{c}"' for c in frame.columns)
            target = str(path).replace("'", "''")
            con.execute(f"COPY (SELECT {cols} FROM frame) TO '{target}' (FORMAT parquet, COMPRESSION zstd)")
            con.unregister("frame")
            written.append(path)
    finally:
        con.close()
    readme = folder / "README.txt"
    readme.write_text(README.format(day=date.today().isoformat()), encoding="utf-8")
    return [*written, readme]


def export_zip(db: Session) -> tuple[bytes, str]:
    """The export as a zip, with its download file name."""
    name = f"syntro-research-{date.today().isoformat()}"
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(buf, "w") as zf:
        for path in write_parquet(db, Path(tmp)):
            # Parquet is already compressed; only the README benefits from deflate
            method = zipfile.ZIP_DEFLATED if path.suffix == ".txt" else zipfile.ZIP_STORED
            zf.write(path, f"{name}/{path.name}", compress_type=method)
    return buf.getvalue(), f"{name}.zip"


def main() -> None:
    parser = argparse.ArgumentParser(description="Export SYNTRO research data to Parquet.")
    parser.add_argument("--out", default=".", help="parent folder (default: current folder)")
    args = parser.parse_args()

    from ..db import SessionLocal

    folder = Path(args.out) / f"syntro-research-{date.today().isoformat()}"
    with SessionLocal() as db:
        paths = write_parquet(db, folder)
    for p in paths:
        print(f"  {p}  ({p.stat().st_size:,} bytes)")
    print(f"Wrote {len(paths)} files to {folder}")


if __name__ == "__main__":
    main()

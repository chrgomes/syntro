"""Saving forecasts: shared by the live and upload endpoints and the watchlist batch."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import ModelVersion, PredictionRun
from . import service
from .adapter import ensure_version, get_predictor, tag


def save_run(db: Session, user_id: int | None, result: dict, label: str,
             version: ModelVersion | None = None) -> tuple[PredictionRun, dict]:
    """
    Saves a forecast as a permanent run, stamped with the current model version. Returns the
    run and the result payload with its version and run id. Raises ModelVersionMismatch when
    the model's settings changed without a version bump.
    """
    version = version or ensure_version(db, get_predictor())
    result = tag(result, version)
    range_z = float(version.settings.get("rangeZ") or 1.96)
    run = PredictionRun(**service.run_fields(result, label, range_z), model_version_id=version.id,
                        created_by_id=user_id)
    db.add(run)
    db.commit()
    return run, {**result, "runId": run.id}

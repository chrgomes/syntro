"""
Predictor adapter: one interface for every forecasting model, and a registry of versions.

Each saved forecast points at the model version that made it (model_versions table), so
the track record can be split by version and an old forecast is never mixed up with a
newer model's.

Changing a model: edit its settings or code, then bump its `version`. The settings are
fingerprinted; if they change while the version stays the same, saving a run fails with a
message asking for the bump. Code changes that the settings don't capture (a new feature,
a different method) need a bump too: that part is up to whoever makes the change.

Adding a model: write a class with name / version / description / settings() / predict(),
and add it to PREDICTORS.
"""
from __future__ import annotations

import hashlib
import json
from typing import Protocol, runtime_checkable

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ModelVersion
from . import engine


class ModelVersionMismatch(RuntimeError):
    """A predictor's settings changed but its version number didn't."""


@runtime_checkable
class Predictor(Protocol):
    name: str          # stable id, e.g. "next-day"
    version: str       # bump on any change that can alter a forecast
    description: str

    def settings(self) -> dict:
        """JSON-ready settings that shape the forecast; fingerprinted per version."""
        ...

    def predict(self, stock: pd.DataFrame, market: pd.DataFrame | None, source: str) -> dict:
        """Run the model. Returns the dashboard payload (see engine.run_prediction)."""
        ...


class NextDayPredictor:
    name = "next-day"
    version = "1.0.0"
    description = ("Ridge regression and gradient boosting on price, volume, market, candlestick, earnings "
                   "and sentiment features, walk-forward tested against a no-change baseline.")

    def settings(self) -> dict:
        return engine.settings()

    def predict(self, stock: pd.DataFrame, market: pd.DataFrame | None, source: str) -> dict:
        return engine.run_prediction(stock, market, source)


PREDICTORS: dict[str, Predictor] = {p.name: p for p in (NextDayPredictor(),)}
DEFAULT_PREDICTOR = "next-day"


def get_predictor(name: str | None = None) -> Predictor:
    try:
        return PREDICTORS[name or DEFAULT_PREDICTOR]
    except KeyError:
        raise ValueError(f"Unknown predictor {name!r}. Available: {', '.join(PREDICTORS)}") from None


def fingerprint(settings: dict) -> str:
    return hashlib.sha256(json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def ensure_version(db: Session, predictor: Predictor) -> ModelVersion:
    """The model_versions row for this predictor version, created on first use."""
    settings = predictor.settings()
    fp = fingerprint(settings)
    row = db.scalar(select(ModelVersion).where(ModelVersion.name == predictor.name,
                                               ModelVersion.version == predictor.version))
    if row is None:
        row = ModelVersion(name=predictor.name, version=predictor.version, description=predictor.description,
                           settings=settings, fingerprint=fp)
        db.add(row)
        db.flush()
    elif row.fingerprint != fp:
        raise ModelVersionMismatch(
            f"The settings of predictor {predictor.name} changed since version {predictor.version} was "
            f"recorded. Bump its version in app/predictor/adapter.py so old and new forecasts stay apart."
        )
    return row


def tag(result: dict, version: ModelVersion) -> dict:
    """Adds the model version to a result payload."""
    return {**result, "modelVersion": {"id": version.id, "name": version.name, "version": version.version}}

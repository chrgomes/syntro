"""Admin preferences: JSON values by key, with defaults filled in for keys not saved yet."""
from __future__ import annotations

from sqlalchemy.orm import Session

from .models import Preference


def get(db: Session, key: str, defaults: dict) -> dict:
    row = db.get(Preference, key)
    return {**defaults, **(row.value if row else {})}


def put(db: Session, key: str, value: dict, *, commit: bool = True) -> dict:
    row = db.get(Preference, key) or Preference(key=key, value={})
    row.value = dict(value)
    db.add(row)
    if commit:
        db.commit()
    return row.value

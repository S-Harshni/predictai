"""Model artifacts: load once per process, verify checksums, and sync the file registry into PostgreSQL."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import joblib
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.predictions.features import FeatureSpec
from app.predictions.models import ModelMetric, ModelRegistry

log = logging.getLogger("predictai.models")


class ModelUnavailable(RuntimeError):
    pass


@dataclass
class LoadedModel:
    version: str
    task: str
    algorithm: str
    model: Any
    spec: FeatureSpec | None
    meta: dict[str, Any]


def _registry_path() -> Path:
    return get_settings().model_dir / "registry.json"


def read_registry() -> dict[str, Any]:
    path = _registry_path()
    if not path.exists():
        raise ModelUnavailable("model registry not found; run scripts/train.py")
    return json.loads(path.read_text())


def _checksum(files: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(files):
        h.update(p.read_bytes())
    return h.hexdigest()


class ModelStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._models: dict[str, LoadedModel] = {}

    def get(self, version: str) -> LoadedModel:
        with self._lock:
            if version in self._models:
                return self._models[version]
            registry = read_registry()
            entry = next((m for m in registry["models"] if m["version"] == version), None)
            if entry is None:
                raise ModelUnavailable(f"unknown model version {version}")
            directory = get_settings().model_dir / version
            meta = json.loads((directory / "metadata.json").read_text())
            files = [directory / f for f in meta["files"]]
            if not all(f.exists() for f in files):
                raise ModelUnavailable(f"artifact files missing for {version}; run scripts/train.py")
            if _checksum(files) != entry["checksum"]:
                raise ModelUnavailable(f"checksum mismatch for {version}: artifact does not match the registry")
            if entry["algorithm"] == "lstm":
                from app.predictions.sequence_model import SequenceModel  # noqa: PLC0415

                model: Any = SequenceModel.load(directory)
            else:
                model = joblib.load(files[0])
            spec = None
            if entry["task"] in ("failure_30", "rul"):
                spec = FeatureSpec.from_dict(meta["feature_schema"])
            loaded = LoadedModel(version, entry["task"], entry["algorithm"], model, spec, entry)
            self._models[version] = loaded
            log.info("model loaded", extra={"version": version})
            return loaded

    def loaded_versions(self) -> list[str]:
        return list(self._models)


STORE = ModelStore()


def sync_registry(db: Session) -> int:
    """Upsert registry.json into model_registry/model_metrics (idempotent). Returns the number of models."""
    registry = read_registry()
    trained_at = datetime.fromisoformat(registry["trained_at"])
    db.execute(update(ModelRegistry).values(is_active=False))
    db.flush()
    for m in registry["models"]:
        row = db.scalar(select(ModelRegistry).where(ModelRegistry.version == m["version"]))
        schema = registry["feature_schema"] if m["task"] != "ai4i_failure" else registry["ai4i_feature_schema"]
        values = {
            "task": m["task"],
            "dataset": m["dataset"],
            "algorithm": m["algorithm"],
            "artifact_uri": m["artifact_uri"],
            "feature_schema": {"version": schema["version"], "checksum": schema.get("checksum")},
            "horizon_cycles": m["horizon_cycles"],
            "checksum": m["checksum"],
            "params": {**m["params"], "decision_threshold": m.get("decision_threshold")},
            "risk_policy": m["risk_policy"],
            "is_active": False,
            "trained_at": trained_at,
        }
        if row is None:
            row = ModelRegistry(version=m["version"], **values)
            db.add(row)
        else:
            for k, v in values.items():
                setattr(row, k, v)
        db.flush()
        db.execute(delete(ModelMetric).where(ModelMetric.model_id == row.id))
        for split_name, metrics in m["metrics"].items():
            for name, value in metrics.items():
                if isinstance(value, int | float) and value is not None:
                    db.add(ModelMetric(model_id=row.id, split_name=split_name, metric_name=name, metric_value=float(value), evaluated_at=trained_at))
    db.flush()
    for m in registry["models"]:
        if m["is_active"]:
            db.execute(update(ModelRegistry).where(ModelRegistry.version == m["version"]).values(is_active=True))
    return len(registry["models"])


def active_model_row(db: Session, task: str) -> ModelRegistry:
    row = db.scalar(select(ModelRegistry).where(ModelRegistry.task == task, ModelRegistry.is_active.is_(True)))
    if row is None:
        raise ModelUnavailable(f"no active model registered for task {task}")
    return row

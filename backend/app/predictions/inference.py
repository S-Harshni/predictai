"""Inference: point-in-time features from stored readings -> failure probability, RUL, risk level, explanation.

Only readings at or before the requested cycle are used. Unsupported horizons, schemas or too-short
histories are rejected with 422 (no silent reinterpretation, no fallback guess).
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.assets.models import Equipment, EquipmentType, SensorReading
from app.core.errors import ServiceUnavailable, Unprocessable
from app.predictions.features import (
    AI4I_FEATURES,
    CMAPSS_SCHEMA,
    HORIZON_CYCLES,
    MIN_HISTORY,
    build_ai4i_features,
    latest_sequence,
    latest_tabular_row,
)
from app.predictions.models import FailurePrediction, ModelRegistry, RulPrediction
from app.predictions.registry import STORE, LoadedModel, ModelUnavailable, active_model_row

log = logging.getLogger("predictai.inference")

ACTIONS = {
    "CRITICAL": "Schedule maintenance before further operation",
    "WARNING": "Schedule preventive inspection",
    "LOW": "Continue routine monitoring",
}
MODEL_LATENCY_MS: list[float] = []  # recent model latencies, exposed via /metrics


@dataclass
class PredictionResult:
    equipment_id: uuid.UUID
    asset_tag: str
    cycle: int
    failure_probability: float
    horizon_cycles: int
    remaining_useful_life_cycles: float
    risk_level: str
    recommended_action: str
    failure_model_version: str
    rul_model_version: str
    failure_model_id: uuid.UUID
    rul_model_id: uuid.UUID
    explanation: list[dict[str, Any]] | None = None
    latency_ms: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


def classify_risk(probability: float, rul: float, policy: dict[str, Any]) -> str:
    if probability >= policy["critical_probability"] or rul <= policy["critical_rul_cycles"]:
        return "CRITICAL"
    if probability >= policy["warning_probability"] or rul <= policy["warning_rul_cycles"]:
        return "WARNING"
    return "LOW"


def load_history(db: Session, equipment: Equipment, cycle: int) -> pd.DataFrame:
    rows = db.execute(
        select(SensorReading.cycle, SensorReading.sensor_schema, SensorReading.sensor_values)
        .where(SensorReading.equipment_id == equipment.id, SensorReading.cycle <= cycle)
        .order_by(SensorReading.cycle.desc())
        .limit(MIN_HISTORY)
    ).all()
    if not rows or rows[0].cycle != cycle:
        raise Unprocessable(f"No reading stored for cycle {cycle}", code="READING_NOT_FOUND")
    if any(r.sensor_schema != CMAPSS_SCHEMA for r in rows):
        raise Unprocessable("Readings use an unsupported sensor schema for this model", code="UNSUPPORTED_SCHEMA")
    if len(rows) < MIN_HISTORY:
        raise Unprocessable(f"At least {MIN_HISTORY} cycles of history are required (have {len(rows)})", code="INSUFFICIENT_HISTORY")
    frame = pd.DataFrame([{"cycle": r.cycle, **r.sensor_values} for r in reversed(rows)])
    if (np.diff(frame["cycle"].to_numpy()) != 1).any():
        raise Unprocessable(f"The last {MIN_HISTORY} cycles must be consecutive", code="INSUFFICIENT_HISTORY")
    return frame


def _explain(model: LoadedModel, row: pd.DataFrame, top: int = 6) -> list[dict[str, Any]] | None:
    """Per-prediction contributions: native SHAP for XGBoost, TreeExplainer for Random Forest, coefficients for logistic."""
    try:
        columns = list(row.columns)
        if model.algorithm == "xgboost":
            import xgboost as xgb  # noqa: PLC0415

            contribs = model.model.get_booster().predict(xgb.DMatrix(row), pred_contribs=True)[0][:-1]
        elif model.algorithm == "random_forest":
            import shap  # noqa: PLC0415

            imputed = model.model.named_steps["impute"].transform(row)
            values = shap.TreeExplainer(model.model.named_steps["model"]).shap_values(imputed, check_additivity=False)
            arr = np.asarray(values)
            contribs = arr[0, :, 1] if arr.ndim == 3 else (arr[1][0] if isinstance(values, list) else arr[0])
        elif model.algorithm == "logreg":
            scaled = model.model.named_steps["scale"].transform(model.model.named_steps["impute"].transform(row))[0]
            contribs = scaled * model.model.named_steps["model"].coef_[0]
        else:
            return None
        order = np.argsort(-np.abs(contribs))[:top]
        return [{"feature": columns[i], "value": round(float(row.iloc[0, i]), 4), "contribution": round(float(contribs[i]), 5)} for i in order]
    except Exception:  # explanation is best-effort; the prediction itself must not fail because of it
        log.exception("explanation failed", extra={"version": model.version})
        return None


def _resolve(db: Session, task: str, version: str | None) -> tuple[ModelRegistry, LoadedModel]:
    try:
        row = active_model_row(db, task) if version is None else db.scalar(select(ModelRegistry).where(ModelRegistry.version == version, ModelRegistry.task == task))
        if row is None:
            raise Unprocessable(f"Model version {version} is not registered for task {task}", code="UNSUPPORTED_MODEL")
        return row, STORE.get(row.version)
    except ModelUnavailable as exc:
        raise ServiceUnavailable(str(exc), code="MODEL_UNAVAILABLE") from exc


def require_supported_type(db: Session, equipment: Equipment) -> None:
    eq_type = db.get(EquipmentType, equipment.type_id)
    if eq_type is None or eq_type.sensor_schema != CMAPSS_SCHEMA:
        raise Unprocessable("This equipment type has no compatible failure model", code="UNSUPPORTED_SCHEMA")


def predict_equipment(
    db: Session,
    equipment: Equipment,
    cycle: int,
    horizon_cycles: int = HORIZON_CYCLES,
    failure_version: str | None = None,
    rul_version: str | None = None,
) -> PredictionResult:
    if horizon_cycles != HORIZON_CYCLES:
        raise Unprocessable(f"Only a {HORIZON_CYCLES}-cycle horizon is supported by the trained models", code="HORIZON_UNSUPPORTED")
    require_supported_type(db, equipment)
    history = load_history(db, equipment, cycle)
    f_row, f_model = _resolve(db, "failure_30", failure_version)
    r_row, r_model = _resolve(db, "rul", rul_version)
    policy = (f_row.risk_policy or active_model_row(db, "failure_30").risk_policy)
    if policy is None:
        raise ServiceUnavailable("No risk policy registered", code="MODEL_UNAVAILABLE")

    started = time.perf_counter()
    assert f_model.spec is not None and r_model.spec is not None
    tab = latest_tabular_row(history, f_model.spec)
    if f_model.algorithm == "lstm":
        probability = float(f_model.model.predict(latest_sequence(history, f_model.spec))[0])
    else:
        probability = float(f_model.model.predict_proba(tab)[0, 1])
    if r_model.algorithm == "lstm":
        rul = float(r_model.model.predict(latest_sequence(history, r_model.spec))[0])
    else:
        rul = float(max(r_model.model.predict(latest_tabular_row(history, r_model.spec))[0], 0.0))
    latency = (time.perf_counter() - started) * 1000
    MODEL_LATENCY_MS.append(latency)
    del MODEL_LATENCY_MS[:-500]
    level = classify_risk(probability, rul, policy)
    return PredictionResult(
        equipment_id=equipment.id,
        asset_tag=equipment.asset_tag,
        cycle=cycle,
        failure_probability=round(probability, 4),
        horizon_cycles=horizon_cycles,
        remaining_useful_life_cycles=round(rul, 1),
        risk_level=level,
        recommended_action=ACTIONS[level],
        failure_model_version=f_row.version,
        rul_model_version=r_row.version,
        failure_model_id=f_row.id,
        rul_model_id=r_row.id,
        explanation=_explain(f_model, tab),
        latency_ms=round(latency, 2),
    )


def persist(db: Session, result: PredictionResult) -> tuple[FailurePrediction, bool]:
    """Idempotent: unique (equipment_id, cycle, model_id). Returns (prediction, created)."""
    rul_id = db.execute(
        insert(RulPrediction)
        .values(equipment_id=result.equipment_id, cycle=result.cycle, model_id=result.rul_model_id, predicted_rul_cycles=result.remaining_useful_life_cycles)
        .on_conflict_do_nothing(index_elements=["equipment_id", "cycle", "model_id"])
        .returning(RulPrediction.id)
    ).scalar_one_or_none()
    if rul_id is None:
        rul_id = db.scalar(select(RulPrediction.id).where(RulPrediction.equipment_id == result.equipment_id, RulPrediction.cycle == result.cycle, RulPrediction.model_id == result.rul_model_id))
    new_id = db.execute(
        insert(FailurePrediction)
        .values(
            equipment_id=result.equipment_id, cycle=result.cycle, model_id=result.failure_model_id, probability=result.failure_probability,
            horizon_cycles=result.horizon_cycles, risk_level=result.risk_level, rul_prediction_id=rul_id, explanation=result.explanation,
        )
        .on_conflict_do_nothing(index_elements=["equipment_id", "cycle", "model_id"])
        .returning(FailurePrediction.id)
    ).scalar_one_or_none()
    pred = db.scalar(select(FailurePrediction).where(FailurePrediction.equipment_id == result.equipment_id, FailurePrediction.cycle == result.cycle, FailurePrediction.model_id == result.failure_model_id))
    assert pred is not None
    return pred, new_id is not None


def predict_ai4i(db: Session, observation: dict[str, Any], version: str | None = None) -> dict[str, Any]:
    row, model = _resolve(db, "ai4i_failure", version)
    frame = build_ai4i_features(pd.DataFrame([observation]))[AI4I_FEATURES]
    probability = float(model.model.predict_proba(frame)[0, 1])
    threshold = float((row.params or {}).get("decision_threshold") or 0.5)
    return {
        "dataset": "ai4i",
        "failure_probability": round(probability, 4),
        "predicted_failure": probability >= threshold,
        "decision_threshold": round(threshold, 4),
        "model_version": row.version,
        "explanation": _explain(model, frame),
        "derived_features": {"temp_diff_k": round(float(frame["temp_diff_k"].iloc[0]), 3), "power_w": round(float(frame["power_w"].iloc[0]), 1)},
    }

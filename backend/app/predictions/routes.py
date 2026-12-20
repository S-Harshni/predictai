import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.models import Equipment, SensorReading
from app.auth.access import AuthContext, get_visible_equipment, visible_equipment_filter
from app.core import cache, rate_limit
from app.core.errors import NotFound, Unprocessable
from app.dependencies import get_db, require
from app.notifications import service as alerts
from app.predictions import inference
from app.predictions.features import HORIZON_CYCLES
from app.predictions.models import ModelMetric, ModelRegistry
from app.predictions.registry import read_registry

router = APIRouter(tags=["predictions"])


class PredictIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    equipment_id: str = Field(min_length=2, max_length=64, description="Asset tag (e.g. EQ-101) or equipment UUID")
    operating_cycle: int | None = Field(default=None, ge=1, description="Defaults to the latest stored cycle")
    prediction_horizon_cycles: int = Field(default=HORIZON_CYCLES, ge=1, le=500)
    failure_model_version: str | None = Field(default=None, max_length=64)
    rul_model_version: str | None = Field(default=None, max_length=64)
    persist: bool = True


class PredictOut(BaseModel):
    equipment_id: str
    equipment_uuid: uuid.UUID
    operating_cycle: int
    failure_probability: float
    prediction_horizon_cycles: int
    remaining_useful_life_cycles: float
    risk_level: Literal["LOW", "WARNING", "CRITICAL"]
    recommended_action: str
    failure_model_version: str
    rul_model_version: str
    explanation: list[dict[str, Any]] | None
    alert_id: uuid.UUID | None = None
    model_latency_ms: float


class RulOut(BaseModel):
    equipment_id: str
    equipment_uuid: uuid.UUID
    operating_cycle: int
    remaining_useful_life_cycles: float
    rul_model_version: str


class Ai4iIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_type: Literal["L", "M", "H"]
    air_temperature_k: float = Field(ge=250, le=350)
    process_temperature_k: float = Field(ge=250, le=360)
    rotational_speed_rpm: float = Field(ge=0, le=5000)
    torque_nm: float = Field(ge=0, le=150)
    tool_wear_min: float = Field(ge=0, le=400)
    model_version: str | None = Field(default=None, max_length=64)


def _resolve_equipment(db: Session, ctx: AuthContext, ref: str) -> Equipment:
    try:
        return get_visible_equipment(ctx, db, uuid.UUID(ref))
    except ValueError:
        eq = db.scalar(select(Equipment).where(func.upper(Equipment.asset_tag) == ref.upper(), visible_equipment_filter(ctx, db)))
        if eq is None:
            raise NotFound("Equipment not found") from None
        return eq


def _run(db: Session, ctx: AuthContext, body: PredictIn) -> tuple[Equipment, inference.PredictionResult, uuid.UUID | None]:
    rate_limit.check("predict", str(ctx.user_id))
    eq = _resolve_equipment(db, ctx, body.equipment_id)
    inference.require_supported_type(db, eq)
    cycle = body.operating_cycle or db.scalar(select(func.max(SensorReading.cycle)).where(SensorReading.equipment_id == eq.id))
    if cycle is None:
        raise Unprocessable("No sensor readings stored for this asset", code="INSUFFICIENT_HISTORY")
    result = inference.predict_equipment(db, eq, cycle, body.prediction_horizon_cycles, body.failure_model_version, body.rul_model_version)
    alert_id = None
    if body.persist and ctx.has("predictions.request") and ctx.manages_facility(eq.facility_id):
        pred, _ = inference.persist(db, result)
        if body.failure_model_version is None:  # alerts only from the active model
            alert, _ = alerts.raise_alert(db, pred, result.recommended_action)
            alert_id = alert.id if alert else None
        cache.invalidate(ctx.org_id, "dashboard")
    return eq, result, alert_id


@router.post("/predict/failure", response_model=PredictOut)
def predict_failure(body: PredictIn, ctx: AuthContext = Depends(require("predictions.read")), db: Session = Depends(get_db)) -> PredictOut:
    eq, r, alert_id = _run(db, ctx, body)
    return PredictOut(
        equipment_id=eq.asset_tag, equipment_uuid=eq.id, operating_cycle=r.cycle, failure_probability=r.failure_probability,
        prediction_horizon_cycles=r.horizon_cycles, remaining_useful_life_cycles=r.remaining_useful_life_cycles, risk_level=r.risk_level,  # type: ignore[arg-type]
        recommended_action=r.recommended_action, failure_model_version=r.failure_model_version, rul_model_version=r.rul_model_version,
        explanation=r.explanation, alert_id=alert_id, model_latency_ms=r.latency_ms,
    )


@router.post("/predict/rul", response_model=RulOut)
def predict_rul(body: PredictIn, ctx: AuthContext = Depends(require("predictions.read")), db: Session = Depends(get_db)) -> RulOut:
    eq, r, _ = _run(db, ctx, body)
    return RulOut(equipment_id=eq.asset_tag, equipment_uuid=eq.id, operating_cycle=r.cycle, remaining_useful_life_cycles=r.remaining_useful_life_cycles, rul_model_version=r.rul_model_version)


@router.post("/predict/failure/ai4i")
def predict_ai4i(body: Ai4iIn, ctx: AuthContext = Depends(require("predictions.read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Current-failure classifier on an AI4I-style process observation (no history needed)."""
    rate_limit.check("predict", str(ctx.user_id))
    obs = {
        "type": body.product_type, "air_temperature_k": body.air_temperature_k, "process_temperature_k": body.process_temperature_k,
        "rotational_speed_rpm": body.rotational_speed_rpm, "torque_nm": body.torque_nm, "tool_wear_min": body.tool_wear_min,
    }
    return inference.predict_ai4i(db, obs, body.model_version)


@router.get("/models/performance")
def model_performance(task: str | None = Query(default=None, pattern="^(failure_30|rul|ai4i_failure)$"), ctx: AuthContext = Depends(require("models.read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    def produce() -> dict[str, Any]:
        q = select(ModelRegistry).order_by(ModelRegistry.task, ModelRegistry.is_active.desc(), ModelRegistry.version)
        if task:
            q = q.where(ModelRegistry.task == task)
        models = list(db.scalars(q))
        metrics: dict[uuid.UUID, dict[str, dict[str, float]]] = {}
        for m in db.scalars(select(ModelMetric).where(ModelMetric.model_id.in_([x.id for x in models]))):
            metrics.setdefault(m.model_id, {}).setdefault(m.split_name, {})[m.metric_name] = m.metric_value
        try:
            reg = read_registry()
            report_meta = {k: reg.get(k) for k in ("trained_at", "seed", "command", "rul_target_cap", "regression_selection", "data_provenance", "duration_seconds")}
        except Exception:
            report_meta = {}
        return {
            "models": [
                {"id": str(m.id), "version": m.version, "task": m.task, "dataset": m.dataset, "algorithm": m.algorithm, "is_active": m.is_active,
                 "horizon_cycles": m.horizon_cycles, "params": m.params, "risk_policy": m.risk_policy, "checksum": m.checksum, "trained_at": m.trained_at.isoformat(),
                 "feature_schema": m.feature_schema, "metrics": metrics.get(m.id, {})}
                for m in models
            ],
            "training": report_meta,
            "evaluation_report": "reports/model_evaluation.md",
        }

    value, _ = cache.cached(ctx.org_id, "models", task or "all", produce)
    return value

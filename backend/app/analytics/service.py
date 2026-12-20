"""Operational analytics. KPI definitions (also in docs/decisions):

* downtime_hours: failure_history.downtime_hours (unplanned) + maintenance_logs duration (planned/corrective work).
* MTBF  = (asset-hours in period - downtime hours) / number of failures (None when no failures).
* MTTR  = unplanned downtime hours / number of failures.
* availability = 1 - downtime hours / asset-hours in period.
* maintenance cost = labor_cost + parts_cost of maintenance logs ending in the period.
Asset-hours count each non-archived asset from max(period start, installed_at) to period end.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.assets.models import Equipment
from app.auth.access import AuthContext, visible_equipment_filter


def scope_ids(db: Session, ctx: AuthContext, facility_id: uuid.UUID | None) -> list[uuid.UUID]:
    q = select(Equipment.id).where(visible_equipment_filter(ctx, db))
    if facility_id:
        q = q.where(Equipment.facility_id == facility_id)
    return list(db.scalars(q))


def period(start: datetime | None, end: datetime | None, days: int = 90) -> tuple[datetime, datetime]:
    end = end or datetime.now(UTC)
    start = start or end - timedelta(days=days)
    return start, end


def kpis(db: Session, ids: list[uuid.UUID], start: datetime, end: datetime) -> dict[str, Any]:
    row = db.execute(
        text(
            """
            WITH assets AS (
                SELECT id, GREATEST(:start, COALESCE(installed_at, :start)) AS since
                FROM equipment WHERE id = ANY(:ids) AND status <> 'ARCHIVED'
            ),
            exposure AS (
                SELECT COALESCE(SUM(GREATEST(EXTRACT(EPOCH FROM (:end - since)) / 3600.0, 0)), 0) AS asset_hours FROM assets
            ),
            failures AS (
                SELECT COUNT(*) AS n, COALESCE(SUM(downtime_hours), 0) AS hours
                FROM failure_history WHERE equipment_id = ANY(:ids) AND occurred_at >= :start AND occurred_at < :end
            ),
            work AS (
                SELECT COUNT(*) AS n,
                       COALESCE(SUM(EXTRACT(EPOCH FROM (actual_end - actual_start)) / 3600.0), 0) AS hours,
                       COALESCE(SUM(labor_cost), 0) AS labor, COALESCE(SUM(parts_cost), 0) AS parts,
                       COUNT(*) FILTER (WHERE maintenance_type = 'PREDICTIVE') AS predictive,
                       COUNT(*) FILTER (WHERE maintenance_type = 'PREVENTIVE') AS preventive,
                       COUNT(*) FILTER (WHERE maintenance_type = 'CORRECTIVE') AS corrective
                FROM maintenance_logs ml
                WHERE equipment_id = ANY(:ids) AND actual_end >= :start AND actual_end < :end
                  AND (work_order_id IS NULL OR EXISTS (SELECT 1 FROM work_orders w WHERE w.id = ml.work_order_id AND w.status = 'COMPLETED'))
            )
            SELECT e.asset_hours, f.n AS failures, f.hours AS failure_hours, w.n AS jobs, w.hours AS work_hours,
                   w.labor, w.parts, w.predictive, w.preventive, w.corrective
            FROM exposure e, failures f, work w
            """
        ),
        {"ids": ids, "start": start, "end": end},
    ).one()
    return derive_kpis(
        asset_count=len(ids), asset_hours=float(row.asset_hours), failures=int(row.failures), failure_hours=float(row.failure_hours),
        jobs=int(row.jobs), work_hours=float(row.work_hours), labor=float(row.labor), parts=float(row.parts),
        jobs_by_type={"PREDICTIVE": int(row.predictive), "PREVENTIVE": int(row.preventive), "CORRECTIVE": int(row.corrective)},
    )


def derive_kpis(*, asset_count: int, asset_hours: float, failures: int, failure_hours: float, jobs: int, work_hours: float,
                labor: float, parts: float, jobs_by_type: dict[str, int]) -> dict[str, Any]:
    """KPI definitions (pure, unit-tested).

    MTBF = operating (up) hours / failures; MTTR = unplanned repair hours / failures;
    availability = 1 - downtime / scheduled asset hours; cost = documented labor + parts.
    """
    downtime = failure_hours + work_hours
    return {
        "asset_count": asset_count,
        "asset_hours": round(asset_hours, 1),
        "failures": failures,
        "maintenance_jobs": jobs,
        "downtime_hours": round(downtime, 1),
        "unplanned_downtime_hours": round(failure_hours, 1),
        "mtbf_hours": round((asset_hours - downtime) / failures, 1) if failures else None,
        "mttr_hours": round(failure_hours / failures, 2) if failures else None,
        "availability": round(1 - downtime / asset_hours, 4) if asset_hours > 0 else None,
        "maintenance_cost": round(labor + parts, 2),
        "labor_cost": round(labor, 2),
        "parts_cost": round(parts, 2),
        "jobs_by_type": jobs_by_type,
    }


def overview(db: Session, ctx: AuthContext, ids: list[uuid.UUID], start: datetime, end: datetime) -> dict[str, Any]:
    p = {"ids": ids, "now": datetime.now(UTC)}
    risk: dict[str, int] = dict(db.execute(text("SELECT risk_level, COUNT(*) FROM equipment_latest_risk_view WHERE equipment_id = ANY(:ids) GROUP BY risk_level"), p).all())  # type: ignore[arg-type]
    status: dict[str, int] = dict(db.execute(text("SELECT status, COUNT(*) FROM equipment WHERE id = ANY(:ids) GROUP BY status"), p).all())  # type: ignore[arg-type]
    alerts: dict[str, int] = dict(db.execute(text("SELECT severity, COUNT(*) FROM alerts WHERE equipment_id = ANY(:ids) AND status IN ('OPEN','ACKNOWLEDGED') GROUP BY severity"), p).all())  # type: ignore[arg-type]
    wo_scope = "equipment_id = ANY(:ids)" + (" AND assignee_id = :uid" if ctx.is_technician_only else "")
    p["uid"] = ctx.user_id
    orders: dict[str, int] = dict(db.execute(text(f"SELECT status, COUNT(*) FROM work_orders WHERE {wo_scope} AND status NOT IN ('COMPLETED','CANCELLED') GROUP BY status"), p).all())  # type: ignore[arg-type]
    overdue = db.execute(text(f"SELECT COUNT(*) FROM work_orders WHERE {wo_scope} AND status NOT IN ('COMPLETED','CANCELLED') AND due_at < :now"), p).scalar_one()
    top = db.execute(
        text(
            """
            SELECT r.equipment_id, e.asset_tag, e.name, r.cycle, r.probability, r.risk_level, r.predicted_rul_cycles, r.created_at
            FROM equipment_latest_risk_view r JOIN equipment e ON e.id = r.equipment_id
            WHERE r.equipment_id = ANY(:ids) AND e.status <> 'ARCHIVED'
            ORDER BY r.probability DESC, r.predicted_rul_cycles ASC NULLS LAST, e.asset_tag LIMIT 8
            """
        ),
        p,
    ).mappings().all()
    upcoming = db.execute(
        text(
            f"""
            SELECT s.start_at, s.end_at, w.id AS work_order_id, w.number, w.title, w.priority, e.asset_tag, u.full_name AS technician
            FROM maintenance_schedule s JOIN work_orders w ON w.id = s.work_order_id JOIN equipment e ON e.id = w.equipment_id
            JOIN users u ON u.id = s.technician_id
            WHERE s.status = 'SCHEDULED' AND s.end_at >= :now AND w.{wo_scope}
            ORDER BY s.start_at LIMIT 8
            """
        ),
        p,
    ).mappings().all()
    low_stock = db.execute(
        text("SELECT COUNT(*) FROM spare_parts WHERE facility_id = ANY(:fids) AND quantity_on_hand - quantity_reserved <= reorder_level"),
        {"fids": list(ctx.facility_ids)},
    ).scalar_one()
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "assets": {"total": len(ids), "by_status": status, "by_risk": {k: risk.get(k, 0) for k in ("CRITICAL", "WARNING", "LOW")}, "without_prediction": max(len(ids) - sum(risk.values()), 0)},
        "alerts": {"active": sum(alerts.values()), "by_severity": {k: alerts.get(k, 0) for k in ("CRITICAL", "WARNING")}},
        "work_orders": {"open": sum(orders.values()), "by_status": orders, "overdue": int(overdue)},
        "parts_below_reorder": int(low_stock),
        "kpis": kpis(db, ids, start, end),
        "top_risk": [dict(r) for r in top],
        "upcoming_maintenance": [dict(r) for r in upcoming],
    }


def downtime(db: Session, ids: list[uuid.UUID], start: datetime, end: datetime, bucket: str) -> dict[str, Any]:
    p = {"ids": ids, "start": start, "end": end, "bucket": bucket}
    series = db.execute(
        text(
            """
            WITH events AS (
                SELECT date_trunc(:bucket, occurred_at) AS b, downtime_hours AS unplanned, 0.0 AS planned, 1 AS failure, 0.0 AS cost
                FROM failure_history WHERE equipment_id = ANY(:ids) AND occurred_at >= :start AND occurred_at < :end
                UNION ALL
                SELECT date_trunc(:bucket, actual_end), 0.0, EXTRACT(EPOCH FROM (actual_end - actual_start)) / 3600.0, 0, labor_cost + parts_cost
                FROM maintenance_logs WHERE equipment_id = ANY(:ids) AND actual_end >= :start AND actual_end < :end
            )
            SELECT b AS bucket, ROUND(SUM(unplanned)::numeric, 1)::float8 AS unplanned_hours, ROUND(SUM(planned)::numeric, 1)::float8 AS planned_hours,
                   SUM(failure) AS failures, ROUND(SUM(cost)::numeric, 2)::float8 AS cost
            FROM events GROUP BY b ORDER BY b
            """
        ),
        p,
    ).mappings().all()
    by_asset = db.execute(
        text(
            """
            SELECT e.id AS equipment_id, e.asset_tag, e.name, t.name AS type_name,
                   COALESCE(f.n, 0) AS failures, ROUND(COALESCE(f.hours, 0)::numeric, 1)::float8 AS unplanned_hours,
                   ROUND(COALESCE(m.hours, 0)::numeric, 1)::float8 AS planned_hours, ROUND(COALESCE(m.cost, 0)::numeric, 2)::float8 AS cost,
                   RANK() OVER (ORDER BY COALESCE(f.hours, 0) + COALESCE(m.hours, 0) DESC) AS downtime_rank
            FROM equipment e JOIN equipment_types t ON t.id = e.type_id
            LEFT JOIN (SELECT equipment_id, COUNT(*) n, SUM(downtime_hours) hours FROM failure_history
                       WHERE occurred_at >= :start AND occurred_at < :end GROUP BY equipment_id) f ON f.equipment_id = e.id
            LEFT JOIN (SELECT equipment_id, SUM(EXTRACT(EPOCH FROM (actual_end - actual_start)) / 3600.0) hours, SUM(labor_cost + parts_cost) cost
                       FROM maintenance_logs WHERE actual_end >= :start AND actual_end < :end GROUP BY equipment_id) m ON m.equipment_id = e.id
            WHERE e.id = ANY(:ids)
            ORDER BY downtime_rank, e.asset_tag LIMIT 20
            """
        ),
        p,
    ).mappings().all()
    by_type = db.execute(
        text(
            """
            SELECT failure_type, COUNT(*) AS failures, ROUND(SUM(downtime_hours)::numeric, 1)::float8 AS hours,
                   ROUND(AVG(downtime_hours)::numeric, 2)::float8 AS mean_hours
            FROM failure_history WHERE equipment_id = ANY(:ids) AND occurred_at >= :start AND occurred_at < :end
            GROUP BY failure_type ORDER BY hours DESC
            """
        ),
        p,
    ).mappings().all()
    return {
        "period": {"from": start.isoformat(), "to": end.isoformat(), "bucket": bucket},
        "series": [{**dict(r), "bucket": r["bucket"].isoformat()} for r in series],
        "by_asset": [dict(r) for r in by_asset],
        "by_failure_type": [dict(r) for r in by_type],
        "kpis": kpis(db, ids, start, end),
    }


REPORT_TYPES = {
    "work_orders": (
        """
        SELECT w.number, w.title, w.priority, w.status, e.asset_tag, f.name AS facility, u.full_name AS assignee,
               w.created_at, w.due_at, w.completed_at, ml.labor_hours, ml.labor_cost, ml.parts_cost, ml.maintenance_type
        FROM work_orders w JOIN equipment e ON e.id = w.equipment_id JOIN facilities f ON f.id = w.facility_id
        LEFT JOIN users u ON u.id = w.assignee_id LEFT JOIN maintenance_logs ml ON ml.work_order_id = w.id
        WHERE w.equipment_id = ANY(:ids) AND w.created_at >= :start AND w.created_at < :end
        ORDER BY w.number
        """
    ),
    "predictions": (
        """
        SELECT e.asset_tag, p.cycle, p.probability, p.horizon_cycles, p.risk_level, r.predicted_rul_cycles,
               m.version AS failure_model_version, p.created_at
        FROM failure_predictions p JOIN equipment e ON e.id = p.equipment_id JOIN model_registry m ON m.id = p.model_id
        LEFT JOIN rul_predictions r ON r.id = p.rul_prediction_id
        WHERE p.equipment_id = ANY(:ids) AND p.created_at >= :start AND p.created_at < :end
        ORDER BY e.asset_tag, p.cycle
        """
    ),
    "downtime": (
        """
        SELECT e.asset_tag, fh.occurred_at, fh.failure_type, fh.downtime_hours, fh.provenance, fh.notes
        FROM failure_history fh JOIN equipment e ON e.id = fh.equipment_id
        WHERE fh.equipment_id = ANY(:ids) AND fh.occurred_at >= :start AND fh.occurred_at < :end
        ORDER BY fh.occurred_at
        """
    ),
    "alerts": (
        """
        SELECT e.asset_tag, a.severity, a.status, a.message, a.occurrences, a.created_at, a.acknowledged_at, a.resolved_at
        FROM alerts a JOIN equipment e ON e.id = a.equipment_id
        WHERE a.equipment_id = ANY(:ids) AND a.created_at >= :start AND a.created_at < :end
        ORDER BY a.created_at
        """
    ),
}

"""Imports every ORM model so Alembic and the metadata see the full schema."""

from app.analytics.models import ReportJob
from app.assets.models import Equipment, EquipmentType, FailureHistory, ProcessedFeature, SensorReading
from app.auth.models import (
    AuditLog,
    Facility,
    FacilityMembership,
    NotificationPreference,
    Organization,
    Permission,
    RefreshToken,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.database import Base
from app.notifications.models import Alert, FailedJob, Notification, OutboxEvent
from app.predictions.models import FailurePrediction, ModelMetric, ModelRegistry, RulPrediction
from app.work_orders.models import (
    MaintenanceLog,
    MaintenanceSchedule,
    SparePart,
    SparePartTransaction,
    WorkOrder,
    WorkOrderHistory,
)

__all__ = [
    "Alert", "AuditLog", "Base", "Equipment", "EquipmentType", "Facility", "FacilityMembership", "FailedJob",
    "FailureHistory", "FailurePrediction", "MaintenanceLog", "MaintenanceSchedule", "ModelMetric", "ModelRegistry",
    "Notification", "NotificationPreference", "Organization", "OutboxEvent", "Permission", "ProcessedFeature",
    "RefreshToken", "ReportJob", "Role", "RolePermission", "RulPrediction", "SensorReading", "SparePart",
    "SparePartTransaction", "User", "UserRole", "WorkOrder", "WorkOrderHistory",
]

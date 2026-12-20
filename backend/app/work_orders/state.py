"""Work order state machine (pure, unit-tested). Who may move an order between which states."""

from __future__ import annotations

from dataclasses import dataclass

OPEN_STATUSES = ("CREATED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW")

# (from, to) -> (permission, actor kind)
#   manager: approver/reviewer for the facility (admins included)
#   assignee: the assigned technician; an admin may act instead only with an explicit, audited override reason
TRANSITIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("CREATED", "APPROVED"): ("work_orders.approve", "manager"),
    ("APPROVED", "ASSIGNED"): ("work_orders.assign", "manager"),
    ("ASSIGNED", "ASSIGNED"): ("work_orders.assign", "manager"),  # reassign / reschedule
    ("ASSIGNED", "IN_PROGRESS"): ("work_orders.execute", "assignee"),
    ("IN_PROGRESS", "UNDER_REVIEW"): ("work_orders.execute", "assignee"),
    ("UNDER_REVIEW", "COMPLETED"): ("work_orders.review", "manager"),
    ("UNDER_REVIEW", "IN_PROGRESS"): ("work_orders.review", "manager"),  # rejected with a reason
}
for _status in OPEN_STATUSES:
    TRANSITIONS[(_status, "CANCELLED")] = ("work_orders.cancel", "manager")

REASON_REQUIRED = {("UNDER_REVIEW", "IN_PROGRESS"), *((s, "CANCELLED") for s in OPEN_STATUSES)}


@dataclass(frozen=True)
class Actor:
    permissions: frozenset[str]
    is_manager_of_facility: bool
    is_assignee: bool
    is_admin: bool


def check(current: str, target: str, actor: Actor, *, override: bool = False) -> str | None:
    """None if allowed, else an error code. Raises nothing so it can be used for UI hints too."""
    rule = TRANSITIONS.get((current, target))
    if rule is None:
        return "INVALID_TRANSITION"
    permission, kind = rule
    if kind == "manager":
        return None if permission in actor.permissions and actor.is_manager_of_facility else "FORBIDDEN"
    if actor.is_assignee and permission in actor.permissions:
        return None
    if actor.is_admin and override and actor.is_manager_of_facility:
        return None
    if actor.is_admin and actor.is_manager_of_facility:
        return "OVERRIDE_REASON_REQUIRED"
    return "FORBIDDEN"


def allowed_targets(current: str, actor: Actor) -> list[str]:
    """Targets this actor may request without an override (admin overrides are a deliberate, separate action)."""
    order = ["APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW", "COMPLETED", "CANCELLED"]
    targets = {dst for (src, dst) in TRANSITIONS if src == current and check(src, dst, actor) is None}
    return sorted(targets, key=order.index)


def override_targets(current: str, actor: Actor) -> list[str]:
    """Technician steps an admin could perform with an explicit override reason."""
    return [dst for (src, dst) in TRANSITIONS if src == current and check(src, dst, actor) == "OVERRIDE_REASON_REQUIRED"]

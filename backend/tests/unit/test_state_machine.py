import pytest

from app.work_orders.state import REASON_REQUIRED, Actor, allowed_targets, check, override_targets

MANAGER = Actor(frozenset({"work_orders.approve", "work_orders.assign", "work_orders.review", "work_orders.cancel"}), True, False, False)
OTHER_MANAGER = Actor(MANAGER.permissions, False, False, False)
ASSIGNEE = Actor(frozenset({"work_orders.execute"}), False, True, False)
TECH = Actor(frozenset({"work_orders.execute"}), False, False, False)
ADMIN = Actor(frozenset({"work_orders.approve", "work_orders.assign", "work_orders.review", "work_orders.cancel", "work_orders.override"}), True, False, True)


@pytest.mark.parametrize(
    ("current", "target", "actor"),
    [
        ("CREATED", "APPROVED", MANAGER),
        ("APPROVED", "ASSIGNED", MANAGER),
        ("ASSIGNED", "ASSIGNED", MANAGER),
        ("ASSIGNED", "IN_PROGRESS", ASSIGNEE),
        ("IN_PROGRESS", "UNDER_REVIEW", ASSIGNEE),
        ("UNDER_REVIEW", "COMPLETED", MANAGER),
        ("UNDER_REVIEW", "IN_PROGRESS", MANAGER),
        ("IN_PROGRESS", "CANCELLED", MANAGER),
    ],
)
def test_allowed_transitions(current, target, actor):
    assert check(current, target, actor) is None


@pytest.mark.parametrize(("current", "target"), [("CREATED", "COMPLETED"), ("COMPLETED", "IN_PROGRESS"), ("CANCELLED", "APPROVED"), ("APPROVED", "IN_PROGRESS")])
def test_invalid_transitions(current, target):
    assert check(current, target, ADMIN, override=True) == "INVALID_TRANSITION"


def test_execution_is_limited_to_the_assignee():
    assert check("ASSIGNED", "IN_PROGRESS", TECH) == "FORBIDDEN"
    assert check("ASSIGNED", "IN_PROGRESS", MANAGER) == "FORBIDDEN"
    assert check("CREATED", "APPROVED", TECH) == "FORBIDDEN"


def test_managers_act_only_in_their_facility():
    assert check("CREATED", "APPROVED", OTHER_MANAGER) == "FORBIDDEN"


def test_admin_needs_an_explicit_override_for_technician_steps():
    assert check("ASSIGNED", "IN_PROGRESS", ADMIN) == "OVERRIDE_REASON_REQUIRED"
    assert check("ASSIGNED", "IN_PROGRESS", ADMIN, override=True) is None
    assert "IN_PROGRESS" not in allowed_targets("ASSIGNED", ADMIN)
    assert "IN_PROGRESS" in override_targets("ASSIGNED", ADMIN)


def test_reasons_required_for_rejection_and_cancellation():
    assert ("UNDER_REVIEW", "IN_PROGRESS") in REASON_REQUIRED
    assert ("CREATED", "CANCELLED") in REASON_REQUIRED
    assert ("CREATED", "APPROVED") not in REASON_REQUIRED


def test_closed_orders_have_no_targets():
    assert allowed_targets("COMPLETED", ADMIN) == []
    assert allowed_targets("CANCELLED", MANAGER) == []

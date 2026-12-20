import pytest

from app.analytics.service import derive_kpis


def kpi(**kw):
    base = dict(asset_count=2, asset_hours=2000.0, failures=4, failure_hours=40.0, jobs=5, work_hours=60.0, labor=900.0,
                parts=350.5, jobs_by_type={"PREDICTIVE": 1, "PREVENTIVE": 3, "CORRECTIVE": 1})
    return derive_kpis(**{**base, **kw})


def test_definitions():
    k = kpi()
    assert k["downtime_hours"] == 100.0
    assert k["mtbf_hours"] == pytest.approx((2000 - 100) / 4)  # operating hours per failure
    assert k["mttr_hours"] == pytest.approx(40 / 4)  # unplanned repair hours per failure
    assert k["availability"] == pytest.approx(1 - 100 / 2000)
    assert k["maintenance_cost"] == pytest.approx(1250.5)


def test_no_failures_means_undefined_mtbf_and_mttr():
    k = kpi(failures=0, failure_hours=0.0)
    assert k["mtbf_hours"] is None and k["mttr_hours"] is None
    assert k["availability"] == pytest.approx(1 - 60 / 2000)


def test_no_exposure_means_undefined_availability():
    assert kpi(asset_hours=0.0, failures=0, failure_hours=0.0, work_hours=0.0)["availability"] is None

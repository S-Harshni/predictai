import pytest

from app.predictions.inference import classify_risk

# Thresholds have the shape of the policy tuned on validation engines (reports/metrics/training_report.json).
POLICY = {"critical_probability": 0.86, "critical_rul_cycles": 28.0, "warning_probability": 0.36, "warning_rul_cycles": 40.0}


@pytest.mark.parametrize(
    ("probability", "rul", "expected"),
    [
        (0.95, 100, "CRITICAL"),  # probability alone
        (0.10, 20, "CRITICAL"),  # RUL alone
        (0.86, 100, "CRITICAL"),  # boundary is inclusive
        (0.50, 100, "WARNING"),
        (0.10, 40, "WARNING"),  # RUL boundary inclusive
        (0.10, 40.01, "LOW"),
        (0.359, 120, "LOW"),
    ],
)
def test_risk_tiers(probability, rul, expected):
    assert classify_risk(probability, rul, POLICY) == expected


def test_critical_wins_over_warning():
    assert classify_risk(0.5, 10, POLICY) == "CRITICAL"

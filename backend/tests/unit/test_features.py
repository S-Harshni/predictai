import numpy as np
import pandas as pd
import pytest

from app.predictions.features import (
    MIN_HISTORY,
    FeatureSpec,
    _trailing_slope,
    add_run_to_failure_labels,
    build_sequences,
    build_tabular_features,
    check_history,
    latest_tabular_row,
)

SPEC = FeatureSpec(sensors=("s2", "s3"), settings=("setting1",))


def unit_frame(unit: int, n: int, start: int = 1) -> pd.DataFrame:
    cycles = np.arange(start, start + n)
    return pd.DataFrame({"unit_id": unit, "cycle": cycles, "setting1": 0.0, "s2": cycles * 2.0, "s3": np.ones(n) * 5.0})


def test_trailing_slope_recovers_a_linear_trend():
    slope = _trailing_slope(np.arange(40, dtype=float) * 3.0 + 7, 10)
    assert np.isnan(slope[:9]).all()
    np.testing.assert_allclose(slope[9:], 3.0)


def test_lags_and_rolling_windows_look_only_backwards():
    feats = build_tabular_features(unit_frame(1, 40), SPEC).set_index("cycle")
    row = feats.loc[35]
    assert row["s2_lag1"] == 34 * 2.0 and row["s2_lag10"] == 25 * 2.0
    assert row["s2_mean5"] == pytest.approx(np.mean([31, 32, 33, 34, 35]) * 2.0)
    assert row["s2_max30"] == 35 * 2.0  # never a future value
    assert row["s3_std10"] == 0.0 and row["s2_slope30"] == pytest.approx(2.0)


def test_features_do_not_mix_units():
    df = pd.concat([unit_frame(1, 35), unit_frame(2, 35, start=1).assign(s2=lambda d: d.s2 + 1000)])
    feats = build_tabular_features(df, SPEC)
    first_of_unit2 = feats[(feats.unit_id == 2)].iloc[0]
    assert np.isnan(first_of_unit2["s2_lag1"])  # would be a unit-1 value if groups leaked


def test_history_must_be_consecutive():
    check_history([5, 6, 7])
    with pytest.raises(ValueError):
        check_history([5, 7, 8])
    with pytest.raises(ValueError):
        build_tabular_features(unit_frame(1, 40).drop(index=10), SPEC)


def test_latest_row_requires_min_history_and_matches_schema():
    with pytest.raises(ValueError):
        latest_tabular_row(unit_frame(1, MIN_HISTORY - 1).drop(columns="unit_id"), SPEC)
    row = latest_tabular_row(unit_frame(1, 50).drop(columns="unit_id"), SPEC)
    assert list(row.columns) == SPEC.tabular_columns and len(row) == 1
    assert not row.isna().any().any()


def test_sequences_end_at_each_cycle():
    windows, keys = build_sequences(unit_frame(1, 32), SPEC)
    assert windows.shape == (3, 30, len(SPEC.sequence_columns))
    assert keys.cycle.tolist() == [30, 31, 32]
    assert windows[-1, -1, 0] == 32  # last step of the last window is the current cycle


def test_run_to_failure_labels():
    labelled = add_run_to_failure_labels(unit_frame(1, 100))
    assert labelled.loc[labelled.cycle == 100, "rul"].item() == 0
    assert labelled.loc[labelled.cycle == 70, "failure_30"].item() == 1
    assert labelled.loc[labelled.cycle == 69, "failure_30"].item() == 0


def test_spec_round_trip_and_mismatch_detection():
    data = SPEC.to_dict()
    assert FeatureSpec.from_dict(data) == SPEC
    data["tabular_columns"] = data["tabular_columns"][:-1]
    with pytest.raises(ValueError, match="mismatch"):
        FeatureSpec.from_dict(data)

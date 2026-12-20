"""Time-series feature engineering shared by offline training and online inference.

The same functions run in machine_learning/training (on the benchmark files) and in the API/worker (on readings
from PostgreSQL), so features cannot drift between the two. Every feature uses only the current and past cycles
of one equipment unit (trailing windows, never centred), so no future information can leak in.

Rows are scored only once a unit has at least MIN_HISTORY consecutive cycles: all lags (max 20) and rolling
windows (max 30) are then complete, and no padding or imputation of history is needed.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

CMAPSS_SCHEMA = "cmapss_fd001_v1"
AI4I_SCHEMA = "ai4i_2020_v1"
FEATURE_SCHEMA_VERSION = "cmapss_fd001_features_v1"
AI4I_FEATURE_SCHEMA_VERSION = "ai4i_features_v1"

SETTINGS = ["setting1", "setting2", "setting3"]
SENSORS = [f"s{i}" for i in range(1, 22)]
CMAPSS_FIELDS = SETTINGS + SENSORS

LAGS = (1, 5, 10, 20)
ROLL_WINDOWS = (5, 10, 30)
SLOPE_WINDOWS = (10, 30)
SEQUENCE_LENGTH = 30
MIN_HISTORY = 30
HORIZON_CYCLES = 30

AI4I_FIELDS = ["type", "air_temperature_k", "process_temperature_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min"]
AI4I_TYPE_CODES = {"L": 0, "M": 1, "H": 2}


@dataclass(frozen=True)
class FeatureSpec:
    """What the trained models expect. Persisted with every artifact and validated at inference."""

    sensors: tuple[str, ...]
    settings: tuple[str, ...]
    version: str = FEATURE_SCHEMA_VERSION

    @property
    def tabular_columns(self) -> list[str]:
        cols = ["cycle", *self.settings]
        for s in self.sensors:
            cols.append(s)
            cols += [f"{s}_lag{k}" for k in LAGS]
            for w in ROLL_WINDOWS:
                cols += [f"{s}_mean{w}", f"{s}_std{w}", f"{s}_min{w}", f"{s}_max{w}"]
            cols.append(f"{s}_diff1")
            cols += [f"{s}_slope{w}" for w in SLOPE_WINDOWS]
        return cols

    @property
    def sequence_columns(self) -> list[str]:
        return ["cycle", *self.settings, *self.sensors]

    def checksum(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:16]

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "sensors": list(self.sensors),
            "settings": list(self.settings),
            "lags": list(LAGS),
            "roll_windows": list(ROLL_WINDOWS),
            "slope_windows": list(SLOPE_WINDOWS),
            "sequence_length": SEQUENCE_LENGTH,
            "min_history": MIN_HISTORY,
            "horizon_cycles": HORIZON_CYCLES,
            "tabular_columns": self.tabular_columns,
            "sequence_columns": self.sequence_columns,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> FeatureSpec:
        spec = cls(sensors=tuple(data["sensors"]), settings=tuple(data["settings"]), version=str(data["version"]))  # type: ignore[arg-type]
        if spec.tabular_columns != list(data["tabular_columns"]):  # type: ignore[call-overload]
            raise ValueError("feature schema mismatch: stored columns differ from this feature builder")
        return spec


def _slope_weights(window: int) -> np.ndarray:
    t = np.arange(window, dtype=float)
    centred = t - t.mean()
    return centred / np.sum(centred**2)


def _trailing_slope(values: np.ndarray, window: int) -> np.ndarray:
    """Least-squares slope of the last `window` points (per cycle); NaN until the window is full."""
    out = np.full(values.shape[0], np.nan)
    if values.shape[0] >= window:
        out[window - 1 :] = np.convolve(values, _slope_weights(window)[::-1], mode="valid")
    return out


def _unit_features(group: pd.DataFrame, spec: FeatureSpec) -> pd.DataFrame:
    group = group.sort_values("cycle")
    cols: dict[str, np.ndarray | pd.Series] = {"cycle": group["cycle"].to_numpy(dtype=float)}
    for s in spec.settings:
        cols[s] = group[s].to_numpy(dtype=float)
    for s in spec.sensors:
        x = group[s].astype(float)
        cols[s] = x.to_numpy()
        for k in LAGS:
            cols[f"{s}_lag{k}"] = x.shift(k).to_numpy()
        for w in ROLL_WINDOWS:
            roll = x.rolling(window=w, min_periods=w)
            cols[f"{s}_mean{w}"] = roll.mean().to_numpy()
            cols[f"{s}_std{w}"] = roll.std(ddof=0).to_numpy()
            cols[f"{s}_min{w}"] = roll.min().to_numpy()
            cols[f"{s}_max{w}"] = roll.max().to_numpy()
        cols[f"{s}_diff1"] = x.diff(1).to_numpy()
        values = x.to_numpy()
        for w in SLOPE_WINDOWS:
            cols[f"{s}_slope{w}"] = _trailing_slope(values, w)
    frame = pd.DataFrame(cols, index=group.index)
    return frame[spec.tabular_columns]


def check_history(cycles: Sequence[int]) -> None:
    """Histories must be consecutive (no gaps) so lag k really means k cycles back."""
    arr = np.asarray(cycles)
    if arr.size and np.any(np.diff(arr) != 1):
        raise ValueError("cycles must be consecutive and strictly increasing within a unit")


def build_tabular_features(df: pd.DataFrame, spec: FeatureSpec, unit_col: str = "unit_id") -> pd.DataFrame:
    """Feature rows for every cycle; rows with cycle position < MIN_HISTORY contain NaNs and must be dropped."""
    parts = []
    for _, group in df.groupby(unit_col, sort=False):
        check_history(group.sort_values("cycle")["cycle"].tolist())
        feats = _unit_features(group, spec)
        feats.insert(0, unit_col, group[unit_col].to_numpy())
        feats["history_len"] = np.arange(1, len(group) + 1)
        parts.append(feats)
    return pd.concat(parts).sort_index()


def complete_rows(features: pd.DataFrame) -> pd.DataFrame:
    return features[features["history_len"] >= MIN_HISTORY]


def build_sequences(df: pd.DataFrame, spec: FeatureSpec, unit_col: str = "unit_id") -> tuple[np.ndarray, pd.DataFrame]:
    """Chronological windows of SEQUENCE_LENGTH past cycles (ending at and including each row's cycle).

    Returns (array[n, SEQUENCE_LENGTH, n_features], index frame with unit_col and cycle per window).
    """
    windows: list[np.ndarray] = []
    keys: list[tuple[object, int]] = []
    cols = spec.sequence_columns
    for unit, group in df.groupby(unit_col, sort=False):
        group = group.sort_values("cycle")
        check_history(group["cycle"].tolist())
        values = group[cols].to_numpy(dtype=np.float32)
        cycles = group["cycle"].to_numpy()
        for end in range(SEQUENCE_LENGTH, len(group) + 1):
            windows.append(values[end - SEQUENCE_LENGTH : end])
            keys.append((unit, int(cycles[end - 1])))
    if not windows:
        return np.empty((0, SEQUENCE_LENGTH, len(cols)), dtype=np.float32), pd.DataFrame(columns=[unit_col, "cycle"])
    return np.stack(windows), pd.DataFrame(keys, columns=[unit_col, "cycle"])


def latest_tabular_row(history: pd.DataFrame, spec: FeatureSpec) -> pd.DataFrame:
    """Single feature row for the last cycle of one unit's history (inference)."""
    if len(history) < MIN_HISTORY:
        raise ValueError(f"at least {MIN_HISTORY} consecutive cycles of history are required")
    history = history.assign(unit_id="x")
    feats = build_tabular_features(history.tail(MIN_HISTORY), spec)
    return feats.iloc[[-1]][spec.tabular_columns]


def latest_sequence(history: pd.DataFrame, spec: FeatureSpec) -> np.ndarray:
    if len(history) < SEQUENCE_LENGTH:
        raise ValueError(f"at least {SEQUENCE_LENGTH} consecutive cycles of history are required")
    tail = history.sort_values("cycle").tail(SEQUENCE_LENGTH)
    check_history(tail["cycle"].tolist())
    return tail[spec.sequence_columns].to_numpy(dtype=np.float32)[np.newaxis, ...]


# ---------- labels (training trajectories only) ----------
def add_run_to_failure_labels(df: pd.DataFrame, unit_col: str = "unit_id", horizon: int = HORIZON_CYCLES) -> pd.DataFrame:
    """RUL = failure cycle - current cycle, valid only for full run-to-failure trajectories (train files)."""
    last_cycle = df.groupby(unit_col)["cycle"].transform("max")
    out = df.copy()
    out["rul"] = last_cycle - out["cycle"]
    out["failure_30"] = (out["rul"] <= horizon).astype(int)
    return out


# ---------- AI4I (tabular, not a time series) ----------
def build_ai4i_features(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["type_code"] = df["type"].map(AI4I_TYPE_CODES).astype(float)
    out["air_temperature_k"] = df["air_temperature_k"].astype(float)
    out["process_temperature_k"] = df["process_temperature_k"].astype(float)
    out["rotational_speed_rpm"] = df["rotational_speed_rpm"].astype(float)
    out["torque_nm"] = df["torque_nm"].astype(float)
    out["tool_wear_min"] = df["tool_wear_min"].astype(float)
    # Physics features: process-air temperature difference and mechanical power P = torque * angular velocity.
    out["temp_diff_k"] = out["process_temperature_k"] - out["air_temperature_k"]
    out["power_w"] = out["torque_nm"] * out["rotational_speed_rpm"] * 2 * math.pi / 60
    return out


AI4I_FEATURES = ["type_code", "air_temperature_k", "process_temperature_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min", "temp_diff_k", "power_w"]


def maintenance_age_cycles(current_cycle: int, last_maintenance_cycle: int | None) -> float | None:
    """Cycles since the last completed maintenance; None when no valid maintenance log exists.

    Stored as operational context. It is not a model input for C-MAPSS, whose trajectories contain no maintenance.
    """
    if last_maintenance_cycle is None or last_maintenance_cycle > current_cycle:
        return None
    return float(current_cycle - last_maintenance_cycle)

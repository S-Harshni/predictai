"""Extract, validate and transform the benchmark datasets (C-MAPSS FD001 and UCI AI4I 2020).

Raw files in data/raw are never modified; processed outputs go to data/processed with a quality report.
Usage: python -m machine_learning.preprocessing.etl
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from machine_learning.paths import DATA_DIR, PROCESSED_DIR, RAW_DIR, REPORTS_DIR, ensure_backend_on_path

ensure_backend_on_path()
from app.predictions.features import CMAPSS_FIELDS, SENSORS, SETTINGS  # noqa: E402

log = logging.getLogger("etl")

CMAPSS_COLUMNS = ["unit_id", "cycle", *CMAPSS_FIELDS]
AI4I_RENAME = {
    "UDI": "udi",
    "Product ID": "product_id",
    "Type": "type",
    "Air temperature [K]": "air_temperature_k",
    "Process temperature [K]": "process_temperature_k",
    "Rotational speed [rpm]": "rotational_speed_rpm",
    "Torque [Nm]": "torque_nm",
    "Tool wear [min]": "tool_wear_min",
    "Machine failure": "machine_failure",
    "TWF": "twf",
    "HDF": "hdf",
    "PWF": "pwf",
    "OSF": "osf",
    "RNF": "rnf",
}
# Plausible physical ranges (units as published). Values outside are reported, not silently dropped:
# extreme readings near failure are kept because they are failure-related signal.
AI4I_RANGES = {
    "air_temperature_k": (250.0, 350.0),
    "process_temperature_k": (250.0, 360.0),
    "rotational_speed_rpm": (0.0, 5000.0),
    "torque_nm": (0.0, 200.0),
    "tool_wear_min": (0.0, 400.0),
}


class SchemaError(ValueError):
    pass


@dataclass
class QualityReport:
    dataset: str
    rows_read: int = 0
    rows_rejected: int = 0
    rejected_reasons: dict[str, int] = field(default_factory=dict)
    checks: dict[str, object] = field(default_factory=dict)

    def reject(self, reason: str, count: int) -> None:
        if count:
            self.rejected_reasons[reason] = self.rejected_reasons.get(reason, 0) + int(count)
            self.rows_rejected += int(count)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------- extract ----------
def read_cmapss(path: Path) -> pd.DataFrame:
    """Whitespace-separated, 26 columns: unit, cycle, 3 operational settings, 21 sensors (trailing spaces)."""
    raw = pd.read_csv(path, sep=r"\s+", header=None, engine="python")
    raw = raw.dropna(axis=1, how="all")
    if raw.shape[1] != len(CMAPSS_COLUMNS):
        raise SchemaError(f"{path.name}: expected {len(CMAPSS_COLUMNS)} columns, found {raw.shape[1]}")
    raw.columns = CMAPSS_COLUMNS
    raw["unit_id"] = raw["unit_id"].astype(int)
    raw["cycle"] = raw["cycle"].astype(int)
    return raw


def read_rul(path: Path) -> pd.Series:
    values = pd.read_csv(path, sep=r"\s+", header=None, engine="python").dropna(axis=1, how="all")
    if values.shape[1] != 1:
        raise SchemaError(f"{path.name}: expected one RUL column")
    series = values.iloc[:, 0].astype(int)
    series.index = range(1, len(series) + 1)
    series.index.name = "unit_id"
    return series.rename("true_rul")


def read_ai4i(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    missing = set(AI4I_RENAME) - set(df.columns)
    if missing:
        raise SchemaError(f"{path.name}: missing columns {sorted(missing)}")
    return df.rename(columns=AI4I_RENAME)[list(AI4I_RENAME.values())]


# ---------- validate ----------
def validate_cmapss(df: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    report.rows_read += len(df)
    numeric = df[CMAPSS_FIELDS].to_numpy(dtype=float)
    nonfinite = ~np.isfinite(numeric).all(axis=1)
    report.reject("non_finite_values", int(nonfinite.sum()))
    df = df.loc[~nonfinite]
    dup = df.duplicated(["unit_id", "cycle"], keep="first")
    report.reject("duplicate_unit_cycle", int(dup.sum()))
    df = df.loc[~dup].sort_values(["unit_id", "cycle"])
    gaps = df.groupby("unit_id")["cycle"].apply(lambda c: bool((c.diff().dropna() != 1).any() or c.iloc[0] != 1))
    report.checks["units_with_gaps_or_late_start"] = int(gaps.sum())
    if gaps.any():
        raise SchemaError(f"non-monotonic or gapped cycles for units {gaps[gaps].index.tolist()[:10]}")
    report.checks["missing_values"] = int(df[CMAPSS_FIELDS].isna().sum().sum())
    report.checks["units"] = int(df["unit_id"].nunique())
    report.checks["cycles_per_unit"] = df.groupby("unit_id")["cycle"].max().describe().round(2).to_dict()
    return df.reset_index(drop=True)


def validate_ai4i(df: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    report.rows_read += len(df)
    report.checks["missing_values"] = int(df.isna().sum().sum())
    na = df.isna().any(axis=1)
    report.reject("missing_values", int(na.sum()))
    df = df.loc[~na]
    dup = df.duplicated(["udi"])
    report.reject("duplicate_udi", int(dup.sum()))
    df = df.loc[~dup]
    bad_type = ~df["type"].isin(["L", "M", "H"])
    report.reject("unknown_type", int(bad_type.sum()))
    df = df.loc[~bad_type]
    out_of_range = {}
    for col, (lo, hi) in AI4I_RANGES.items():
        out_of_range[col] = int(((df[col] < lo) | (df[col] > hi)).sum())
    report.checks["out_of_physical_range"] = out_of_range
    report.checks["class_balance"] = df["machine_failure"].value_counts().sort_index().to_dict()
    report.checks["failure_modes"] = {m: int(df[m].sum()) for m in ["twf", "hdf", "pwf", "osf", "rnf"]}
    # Documented dataset quirk: a few rows have a failure mode flag without the machine_failure label and vice versa.
    modes = df[["twf", "hdf", "pwf", "osf", "rnf"]].sum(axis=1)
    report.checks["label_without_mode"] = int(((df["machine_failure"] == 1) & (modes == 0)).sum())
    report.checks["mode_without_label"] = int(((df["machine_failure"] == 0) & (modes > 0)).sum())
    return df.reset_index(drop=True)


# ---------- transform ----------
def constant_columns(train: pd.DataFrame, columns: list[str]) -> list[str]:
    """Columns that are constant in the TRAINING data: at most two distinct values (one quantisation step)."""
    return [c for c in columns if train[c].nunique() <= 2]


def informative_columns(train: pd.DataFrame) -> tuple[list[str], list[str], dict[str, float]]:
    stds = {c: float(train[c].std(ddof=0)) for c in CMAPSS_FIELDS}
    drop = set(constant_columns(train, CMAPSS_FIELDS))
    sensors = [s for s in SENSORS if s not in drop]
    settings = [s for s in SETTINGS if s not in drop]
    return sensors, settings, stds


def run(raw_dir: Path = RAW_DIR, out_dir: Path = PROCESSED_DIR) -> dict[str, object]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cm = raw_dir / "cmapss"
    reports: dict[str, QualityReport] = {}

    train_report = QualityReport("cmapss_fd001_train")
    train = validate_cmapss(read_cmapss(cm / "train_FD001.txt"), train_report)
    test_report = QualityReport("cmapss_fd001_test")
    test = validate_cmapss(read_cmapss(cm / "test_FD001.txt"), test_report)
    rul = read_rul(cm / "RUL_FD001.txt")
    if set(rul.index) != set(test["unit_id"].unique()):
        raise SchemaError("RUL_FD001 does not align with test units")
    test_report.checks["rul_labels"] = int(len(rul))

    sensors, settings, stds = informative_columns(train)
    dropped = [c for c in CMAPSS_FIELDS if c not in sensors + settings]
    train_report.checks["dropped_constant_columns"] = dropped
    train_report.checks["training_std"] = {k: round(v, 6) for k, v in stds.items()}

    ai_report = QualityReport("ai4i_2020")
    ai4i = validate_ai4i(read_ai4i(raw_dir / "ai4i" / "ai4i2020.csv"), ai_report)
    reports = {"cmapss_train": train_report, "cmapss_test": test_report, "ai4i": ai_report}

    train.to_csv(out_dir / "cmapss_fd001_train.csv", index=False)
    test.to_csv(out_dir / "cmapss_fd001_test.csv", index=False)
    rul.reset_index().to_csv(out_dir / "cmapss_fd001_test_rul.csv", index=False)
    ai4i.to_csv(out_dir / "ai4i_2020.csv", index=False)

    schema = {
        "cmapss": {"sensors": sensors, "settings": settings, "dropped": dropped, "fitted_on": "train_FD001 only"},
        "raw_checksums": {
            str(p.relative_to(DATA_DIR)): sha256_file(p)
            for p in sorted((raw_dir / "cmapss").glob("*.txt")) + [raw_dir / "ai4i" / "ai4i2020.csv"]
        },
    }
    (out_dir / "feature_columns.json").write_text(json.dumps(schema, indent=2))
    quality = {name: r.__dict__ for name, r in reports.items()}
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "data_quality.json").write_text(json.dumps(quality, indent=2, default=str))
    for name, r in reports.items():
        log.info("%s: read=%d rejected=%d %s", name, r.rows_read, r.rows_rejected, r.rejected_reasons)
    return {"schema": schema, "quality": quality}


def load_processed(out_dir: Path = PROCESSED_DIR) -> dict[str, object]:
    return {
        "train": pd.read_csv(out_dir / "cmapss_fd001_train.csv"),
        "test": pd.read_csv(out_dir / "cmapss_fd001_test.csv"),
        "test_rul": pd.read_csv(out_dir / "cmapss_fd001_test_rul.csv").set_index("unit_id")["true_rul"],
        "ai4i": pd.read_csv(out_dir / "ai4i_2020.csv"),
        "columns": json.loads((out_dir / "feature_columns.json").read_text()),
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = run()
    print(json.dumps(result["schema"]["cmapss"], indent=2))

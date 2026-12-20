"""ML checks: leakage-free splits, feature schema, artifact loading and reproducible metrics.

Data-dependent checks need the processed datasets (python scripts/download.py && python -m machine_learning.preprocessing.etl).
"""

from __future__ import annotations

import json
import shutil

import numpy as np
import pandas as pd
import pytest

from app.config import get_settings
from app.predictions import registry
from app.predictions.features import FeatureSpec
from machine_learning.evaluation import metrics as M
from machine_learning.paths import PROCESSED_DIR, REPORTS_DIR
from machine_learning.training.splits import split_ai4i, split_engines

needs_data = pytest.mark.skipif(not (PROCESSED_DIR / "cmapss_fd001_train.csv").exists(), reason="processed data not built")


def test_engine_split_is_disjoint_complete_and_deterministic():
    units = np.repeat(np.arange(1, 101), 3)  # many rows per engine
    a, b = split_engines(units), split_engines(units)
    assert a == b
    train, val, hold = map(set, (a["train"], a["validation"], a["policy_holdout"]))
    assert not (train & val or train & hold or val & hold)
    assert train | val | hold == set(range(1, 101))
    assert (len(train), len(val), len(hold)) == (70, 15, 15)


def test_ai4i_split_is_disjoint_and_stratified():
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"machine_failure": (rng.random(2000) < 0.034).astype(int)})
    s = split_ai4i(df)
    assert not set(s["train"]) & set(s["test"]) and not set(s["validation"]) & set(s["test"])
    assert len(s["train"]) + len(s["validation"]) + len(s["test"]) == len(df)
    rates = [df.loc[s[k], "machine_failure"].mean() for k in ("train", "validation", "test")]
    assert max(rates) - min(rates) < 0.01


def test_training_report_split_matches_the_split_function():
    report = json.loads((REPORTS_DIR / "metrics" / "training_report.json").read_text())
    assert report["split"] == split_engines(np.arange(1, 101))


def test_registry_feature_schema_matches_the_feature_builder():
    reg = registry.read_registry()
    spec = FeatureSpec.from_dict(reg["feature_schema"])  # raises on any column drift
    assert len(spec.tabular_columns) == len(reg["feature_schema"]["tabular_columns"])
    for entry in reg["models"]:
        meta = json.loads((get_settings().model_dir / entry["version"] / "metadata.json").read_text())
        if entry["task"] in ("failure_30", "rul"):
            assert meta["feature_schema"]["tabular_columns"] == reg["feature_schema"]["tabular_columns"], entry["version"]


@pytest.mark.parametrize("version", [m["version"] for m in registry.read_registry()["models"]])
def test_every_registered_artifact_loads_with_a_valid_checksum(version):
    loaded = registry.ModelStore().get(version)
    assert loaded.version == version and loaded.model is not None


def test_tampered_artifact_is_refused(tmp_path, monkeypatch):
    src = get_settings().model_dir
    dst = tmp_path / "artifacts"
    shutil.copytree(src / "logreg-fd001-v1", dst / "logreg-fd001-v1")
    shutil.copy(src / "registry.json", dst / "registry.json")
    meta = json.loads((dst / "logreg-fd001-v1" / "metadata.json").read_text())
    (dst / "logreg-fd001-v1" / meta["files"][0]).write_bytes(b"not a model")
    monkeypatch.setattr(get_settings(), "model_dir", dst)
    with pytest.raises(registry.ModelUnavailable, match="checksum"):
        registry.ModelStore().get("logreg-fd001-v1")


def test_unknown_version_is_refused():
    with pytest.raises(registry.ModelUnavailable):
        registry.ModelStore().get("does-not-exist-v9")


@needs_data
def test_saved_models_reproduce_the_reported_test_metrics():
    from machine_learning.evaluation.report import reconstruct  # noqa: PLC0415

    r = reconstruct()
    test = r["d"]["test"]
    report = r["report"]
    proba = r["cls"]["logreg"]["model"].predict_proba(test["X"])[:, 1]
    expected = report["classification"]["logreg"]["test"]
    got = M.classification_metrics(test["y"], proba, expected["threshold"])
    for key in ("pr_auc", "roc_auc", "precision", "recall", "f1"):
        assert got[key] == pytest.approx(expected[key], abs=1e-4), key
    rul = np.clip(r["reg"]["xgboost"]["model"].predict(test["X"]), 0, None)
    reg = M.regression_metrics(test["rul"], rul)
    assert reg["rmse"] == pytest.approx(report["regression"]["xgboost"]["test"]["rmse"], abs=1e-3)
    assert reg["rmse"] < report["regression"]["baseline"]["test"]["rmse"]  # beats the median-life baseline

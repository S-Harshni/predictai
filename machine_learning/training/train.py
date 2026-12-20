"""Train, select and register all models.

Tasks (C-MAPSS FD001): failure within the next 30 cycles (binary) and remaining useful life (cycles).
Task (UCI AI4I 2020): current machine failure (binary, separate tabular classifier).

Models per C-MAPSS task: baseline (logistic regression / median-life RUL), Random Forest, XGBoost, LSTM.
Selection uses validation engines only; the official test engines are evaluated once, at the end.
Usage: python -m machine_learning.training.train   (or scripts/train.py)
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import random
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, XGBRegressor

from machine_learning.evaluation import metrics as M
from machine_learning.paths import ARTIFACT_DIR, REPORTS_DIR, ensure_backend_on_path
from machine_learning.preprocessing.etl import load_processed
from machine_learning.training.splits import SEED, split_ai4i, split_engines

ensure_backend_on_path()
from app.predictions.baselines import MedianLifeRulBaseline  # noqa: E402
from app.predictions.features import (  # noqa: E402
    AI4I_FEATURE_SCHEMA_VERSION,
    AI4I_FEATURES,
    HORIZON_CYCLES,
    SEQUENCE_LENGTH,
    FeatureSpec,
    add_run_to_failure_labels,
    build_ai4i_features,
    build_sequences,
    build_tabular_features,
    complete_rows,
)
from app.predictions.sequence_model import SequenceModel  # noqa: E402

log = logging.getLogger("train")
RUL_CAP = 125  # piecewise-linear target: early-life RUL is not identifiable from sensors (documented choice)
# Regression selection uses validation rows inside the official test label range (true RUL <= 150; RUL_FD001 max is 145).
EOL_RUL = 150
TRAIN_COMMAND = "python scripts/train.py"
METRICS_DIR = REPORTS_DIR / "metrics"


# ---------------------------------------------------------------- helpers
def set_seeds(seed: int = SEED) -> None:
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)


def file_sha256(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.read_bytes())
    return h.hexdigest()


def grid(**params: list[Any]) -> list[dict[str, Any]]:
    keys = list(params)
    return [dict(zip(keys, values, strict=True)) for values in itertools.product(*(params[k] for k in keys))]


def to_py(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): to_py(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [to_py(v) for v in obj]
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return None if not np.isfinite(obj) else round(float(obj), 6)
    if isinstance(obj, float):
        return None if not np.isfinite(obj) else round(obj, 6)
    return obj


# ---------------------------------------------------------------- data
def prepare_cmapss(data: dict[str, Any], spec: FeatureSpec, split: dict[str, list[int]]) -> dict[str, Any]:
    labeled = add_run_to_failure_labels(data["train"])
    feats = complete_rows(build_tabular_features(labeled, spec))
    feats = feats.join(labeled[["rul", "failure_30"]])
    out: dict[str, Any] = {}
    for name in ("train", "validation", "policy_holdout"):
        part = feats[feats["unit_id"].isin(split[name])]
        out[name] = {"X": part[spec.tabular_columns], "rul": part["rul"].to_numpy(), "y": part["failure_30"].to_numpy(), "units": part["unit_id"].to_numpy(), "cycle": part["cycle"].to_numpy()}
        seq_df = labeled[labeled["unit_id"].isin(split[name])]
        windows, keys = build_sequences(seq_df, spec)
        lab = keys.merge(seq_df[["unit_id", "cycle", "rul", "failure_30"]], on=["unit_id", "cycle"], how="left")
        out[name]["seq"] = windows
        out[name]["seq_rul"] = lab["rul"].to_numpy()
        out[name]["seq_y"] = lab["failure_30"].to_numpy()
        out[name]["seq_units"] = lab["unit_id"].to_numpy()

    # Official test: last observed cycle of each truncated test engine; true RUL comes from RUL_FD001 only.
    test = data["test"]
    tfeats = complete_rows(build_tabular_features(test, spec))
    last = tfeats.loc[tfeats.groupby("unit_id")["cycle"].idxmax()].sort_values("unit_id")
    true_rul = data["test_rul"].loc[last["unit_id"].to_numpy()].to_numpy()
    windows = np.stack(
        [g.sort_values("cycle")[spec.sequence_columns].to_numpy(dtype=np.float32)[-SEQUENCE_LENGTH:] for _, g in test.groupby("unit_id", sort=True)]
    )
    out["test"] = {
        "X": last[spec.tabular_columns],
        "rul": true_rul,
        "y": (true_rul <= HORIZON_CYCLES).astype(int),
        "units": last["unit_id"].to_numpy(),
        "cycle": last["cycle"].to_numpy(),
        "seq": windows,
    }
    lives = labeled.groupby("unit_id")["cycle"].max()
    out["train_lives"] = lives.loc[split["train"]].to_numpy()
    return out


# ---------------------------------------------------------------- model builders
def logreg(params: dict[str, Any]) -> Pipeline:
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            ("model", LogisticRegression(C=params["C"], class_weight="balanced", max_iter=3000, random_state=SEED)),
        ]
    )


def rf_classifier(params: dict[str, Any]) -> Pipeline:
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("model", RandomForestClassifier(n_estimators=200, class_weight="balanced_subsample", n_jobs=-1, random_state=SEED, **params)),
        ]
    )


def rf_regressor(params: dict[str, Any]) -> Pipeline:
    return Pipeline(
        [("impute", SimpleImputer(strategy="median")), ("model", RandomForestRegressor(n_estimators=200, n_jobs=-1, random_state=SEED, **params))]
    )


def xgb_classifier(params: dict[str, Any], pos_weight: float) -> XGBClassifier:
    return XGBClassifier(
        n_estimators=300, subsample=0.8, colsample_bytree=0.8, tree_method="hist", scale_pos_weight=pos_weight,
        eval_metric="aucpr", random_state=SEED, n_jobs=-1, **params,
    )


def xgb_regressor(params: dict[str, Any]) -> XGBRegressor:
    return XGBRegressor(n_estimators=300, subsample=0.8, colsample_bytree=0.8, tree_method="hist", random_state=SEED, n_jobs=-1, **params)


def build_lstm(n_features: int, kind: str) -> Any:
    import tensorflow as tf

    layers = tf.keras.layers
    model = tf.keras.Sequential(
        [
            layers.Input(shape=(SEQUENCE_LENGTH, n_features)),
            layers.LSTM(64, return_sequences=True),
            layers.Dropout(0.2),
            layers.LSTM(32),
            layers.Dense(16, activation="relu"),
            layers.Dense(1, activation="sigmoid" if kind == "classifier" else "linear"),
        ]
    )
    if kind == "classifier":
        model.compile(optimizer=tf.keras.optimizers.Adam(1e-3), loss="binary_crossentropy", metrics=[tf.keras.metrics.AUC(curve="PR", name="pr_auc")])
    else:
        model.compile(optimizer=tf.keras.optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model


def train_lstm(d: dict[str, Any], kind: str) -> tuple[SequenceModel, dict[str, Any]]:
    import tensorflow as tf

    tf.keras.utils.set_random_seed(SEED)
    tf.config.experimental.enable_op_determinism()
    Xtr, Xva = d["train"]["seq"], d["validation"]["seq"]
    flat = Xtr.reshape(-1, Xtr.shape[-1])
    mean, scale = flat.mean(axis=0), flat.std(axis=0)
    scale[scale == 0] = 1.0
    if kind == "classifier":
        ytr, yva = d["train"]["seq_y"].astype(np.float32), d["validation"]["seq_y"].astype(np.float32)
        pos = ytr.mean()
        class_weight = {0: 0.5 / (1 - pos), 1: 0.5 / pos}
    else:
        ytr = np.minimum(d["train"]["seq_rul"], RUL_CAP).astype(np.float32)
        yva = np.minimum(d["validation"]["seq_rul"], RUL_CAP).astype(np.float32)
        class_weight = None
    wrapper = SequenceModel(build_lstm(Xtr.shape[-1], kind), mean, scale, kind, RUL_CAP if kind == "regressor" else None)
    stop = tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=6, restore_best_weights=True)
    started = time.time()
    history = wrapper.model.fit(
        wrapper.transform(Xtr), ytr, validation_data=(wrapper.transform(Xva), yva), epochs=80, batch_size=256,
        callbacks=[stop], class_weight=class_weight, verbose=0, shuffle=True,
    )
    info = {
        "epochs_run": len(history.history["loss"]),
        "best_epoch": int(np.argmin(history.history["val_loss"])) + 1,
        "train_seconds": round(time.time() - started, 1),
        "history": {k: [round(float(v), 5) for v in vals] for k, vals in history.history.items()},
    }
    return wrapper, info


# ---------------------------------------------------------------- C-MAPSS training
def fit_classifiers(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    Xtr, ytr, Xva, yva = d["train"]["X"], d["train"]["y"], d["validation"]["X"], d["validation"]["y"]
    pos_weight = float((ytr == 0).sum() / max((ytr == 1).sum(), 1))
    candidates = {
        "logreg": (logreg, grid(C=[0.1, 1.0])),
        "random_forest": (rf_classifier, grid(min_samples_leaf=[5, 20], max_features=["sqrt", 0.3])),
        "xgboost": (lambda p: xgb_classifier(p, pos_weight), grid(max_depth=[3, 5], learning_rate=[0.05, 0.1], reg_lambda=[1.0, 10.0])),
    }
    results: dict[str, dict[str, Any]] = {}
    for name, (builder, params_grid) in candidates.items():
        best: dict[str, Any] | None = None
        for params in params_grid:
            model = builder(params).fit(Xtr, ytr)
            proba = model.predict_proba(Xva)[:, 1]
            score = M.classification_metrics(yva, proba, 0.5)["pr_auc"]
            log.info("classifier %s %s val PR-AUC=%.4f", name, params, score)
            if best is None or score > best["val_pr_auc"]:
                best = {"model": model, "params": params, "val_pr_auc": score, "val_proba": proba}
        assert best is not None
        results[name] = best
    lstm, info = train_lstm(d, "classifier")
    proba = lstm.predict(d["validation"]["seq"])
    results["lstm"] = {"model": lstm, "params": {"layers": "LSTM64-Dropout0.2-LSTM32-Dense16-sigmoid", **{k: v for k, v in info.items() if k != "history"}}, "val_pr_auc": M.classification_metrics(d["validation"]["seq_y"], proba, 0.5)["pr_auc"], "val_proba": proba, "history": info["history"]}
    log.info("classifier lstm val PR-AUC=%.4f (%s epochs)", results["lstm"]["val_pr_auc"], info["epochs_run"])
    return results


def fit_regressors(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    Xtr, Xva = d["train"]["X"], d["validation"]["X"]
    ytr = np.minimum(d["train"]["rul"], RUL_CAP)
    yva_true = d["validation"]["rul"]
    eol = yva_true <= EOL_RUL
    results: dict[str, dict[str, Any]] = {}
    baseline = MedianLifeRulBaseline().fit(d["train_lives"])
    pred = baseline.predict(Xva)
    results["baseline"] = {"model": baseline, "params": {"median_life": baseline.median_life_}, "val_rmse": M.regression_metrics(yva_true[eol], pred[eol])["rmse"], "val_pred": pred}
    candidates = {
        "random_forest": (rf_regressor, grid(min_samples_leaf=[5, 20], max_features=["sqrt", 0.3])),
        "xgboost": (xgb_regressor, grid(max_depth=[3, 5], learning_rate=[0.05, 0.1], reg_lambda=[1.0, 10.0])),
    }
    for name, (builder, params_grid) in candidates.items():
        best: dict[str, Any] | None = None
        for params in params_grid:
            model = builder(params).fit(Xtr, ytr)
            pred = np.maximum(model.predict(Xva), 0)
            score = M.regression_metrics(yva_true[eol], pred[eol])["rmse"]
            log.info("regressor %s %s val RMSE=%.3f", name, params, score)
            if best is None or score < best["val_rmse"]:
                best = {"model": model, "params": {**params, "target_cap": RUL_CAP}, "val_rmse": score, "val_pred": pred}
        assert best is not None
        results[name] = best
    lstm, info = train_lstm(d, "regressor")
    pred = lstm.predict(d["validation"]["seq"])
    seq_true = d["validation"]["seq_rul"]
    seq_eol = seq_true <= EOL_RUL
    results["lstm"] = {"model": lstm, "params": {"layers": "LSTM64-Dropout0.2-LSTM32-Dense16-linear", "target_cap": RUL_CAP, **{k: v for k, v in info.items() if k != "history"}}, "val_rmse": M.regression_metrics(seq_true[seq_eol], pred[seq_eol])["rmse"], "val_pred": pred, "history": info["history"]}
    log.info("regressor lstm val RMSE=%.3f (%s epochs)", results["lstm"]["val_rmse"], info["epochs_run"])
    return results


def predict_split(name: str, entry: dict[str, Any], d: dict[str, Any], split: str, kind: str) -> np.ndarray:
    model = entry["model"]
    if name == "lstm":
        return model.predict(d[split]["seq"])
    if kind == "classifier":
        return model.predict_proba(d[split]["X"])[:, 1]
    return np.maximum(model.predict(d[split]["X"]), 0)


def tune_risk_policy(y_val: np.ndarray, proba: np.ndarray, rul_pred: np.ndarray) -> dict[str, Any]:
    """Two tiers tuned on validation engines (never on test):

    CRITICAL = high confidence: lowest threshold reaching 95% precision (fallback: blueprint example 75% / RUL 15).
    WARNING  = early warning: most selective threshold that still catches 98% of engines failing within the horizon
               (fallback: blueprint example 40% / RUL 50).
    RUL cut-offs use the same rules with "predicted RUL <= t" as the score (lower RUL = riskier).
    """
    warn_p = M.recall_threshold(y_val, proba, 0.98)
    crit_p = M.precision_threshold(y_val, proba, 0.95) or 0.75
    crit_p = max(crit_p, warn_p)
    score = -rul_pred
    warn_r = -M.recall_threshold(y_val, score, 0.98)
    crit_r_score = M.precision_threshold(y_val, score, 0.95)
    crit_r = -crit_r_score if crit_r_score is not None else 15.0
    crit_r = min(crit_r, warn_r)
    return {
        "critical_probability": round(float(crit_p), 4),
        "warning_probability": round(float(warn_p), 4),
        "critical_rul_cycles": round(float(crit_r), 2),
        "warning_rul_cycles": round(float(warn_r), 2),
        "horizon_cycles": HORIZON_CYCLES,
        "tuned_on": "validation engines",
        "rule": "CRITICAL if p >= critical_probability or RUL <= critical_rul_cycles; WARNING if p >= warning_probability or RUL <= warning_rul_cycles; else LOW",
    }


def risk_levels(proba: np.ndarray, rul: np.ndarray, policy: dict[str, Any]) -> np.ndarray:
    crit = (proba >= policy["critical_probability"]) | (rul <= policy["critical_rul_cycles"])
    warn = (proba >= policy["warning_probability"]) | (rul <= policy["warning_rul_cycles"])
    return np.where(crit, "CRITICAL", np.where(warn, "WARNING", "LOW"))


# ---------------------------------------------------------------- persistence
def save_artifact(version: str, model: Any, extra: dict[str, Any]) -> tuple[str, str]:
    directory = ARTIFACT_DIR / version
    directory.mkdir(parents=True, exist_ok=True)
    if isinstance(model, SequenceModel):
        files = model.save(directory)
    else:
        path = directory / "model.joblib"
        joblib.dump(model, path, compress=3)
        files = [path]
    checksum = file_sha256(files)
    (directory / "metadata.json").write_text(json.dumps(to_py({**extra, "checksum": checksum, "files": [f.name for f in files]}), indent=2))
    return str(directory.relative_to(ARTIFACT_DIR.parent.parent)), checksum


def train_all() -> dict[str, Any]:
    set_seeds()
    started = time.time()
    data = load_processed()
    cols = data["columns"]["cmapss"]
    spec = FeatureSpec(sensors=tuple(cols["sensors"]), settings=tuple(cols["settings"]))
    split = split_engines(data["train"]["unit_id"].to_numpy())
    d = prepare_cmapss(data, spec, split)
    log.info("rows: train=%d validation=%d policy=%d test_engines=%d features=%d", len(d["train"]["X"]), len(d["validation"]["X"]), len(d["policy_holdout"]["X"]), len(d["test"]["X"]), len(spec.tabular_columns))

    cls = fit_classifiers(d)
    reg = fit_regressors(d)
    best_cls = max(cls, key=lambda k: cls[k]["val_pr_auc"])
    best_reg = min(reg, key=lambda k: reg[k]["val_rmse"])
    log.info("selected classifier=%s regressor=%s", best_cls, best_reg)

    # Risk policy from the selected models' validation predictions (aligned on the same validation rows).
    if best_cls == "lstm" or best_reg == "lstm":
        y_val = d["validation"]["seq_y"]
        p_val = cls[best_cls]["val_proba"] if best_cls == "lstm" else cls[best_cls]["model"].predict_proba(d["validation"]["X"])[:, 1]
        r_val = reg[best_reg]["val_pred"] if best_reg == "lstm" else np.maximum(reg[best_reg]["model"].predict(d["validation"]["X"]), 0)
    else:
        y_val, p_val, r_val = d["validation"]["y"], cls[best_cls]["val_proba"], reg[best_reg]["val_pred"]
    policy = tune_risk_policy(y_val, p_val, r_val)

    trained_at = datetime.now(UTC).isoformat(timespec="seconds")
    schema = {**spec.to_dict(), "checksum": spec.checksum()}
    registry: list[dict[str, Any]] = []
    report: dict[str, Any] = {"split": split, "rows": {k: int(len(d[k]["X"])) for k in ("train", "validation", "policy_holdout", "test")}, "feature_count": len(spec.tabular_columns), "classification": {}, "regression": {}}

    names = {"logreg": "logreg", "random_forest": "rf", "xgboost": "xgb", "lstm": "lstm", "baseline": "baseline"}
    test_preds: dict[str, dict[str, np.ndarray]] = {"classification": {}, "regression": {}}
    for name, entry in cls.items():
        val_y = d["validation"]["seq_y"] if name == "lstm" else d["validation"]["y"]
        val_threshold = M.f1_optimal_threshold(val_y, entry["val_proba"])
        test_proba = predict_split(name, entry, d, "test", "classifier")
        test_preds["classification"][name] = test_proba
        metrics = {
            "validation": M.classification_metrics(val_y, entry["val_proba"], val_threshold),
            "test": M.classification_metrics(d["test"]["y"], test_proba, val_threshold),
        }
        version = f"{names[name]}-fd001-v1"
        uri, checksum = save_artifact(version, entry["model"], {"version": version, "task": "failure_30", "algorithm": name, "params": entry["params"], "feature_schema": schema})
        report["classification"][name] = {"version": version, "params": entry["params"], **metrics, "selected": name == best_cls}
        registry.append({"version": version, "task": "failure_30", "dataset": "C-MAPSS FD001", "algorithm": name, "artifact_uri": uri, "checksum": checksum, "horizon_cycles": HORIZON_CYCLES, "params": entry["params"], "decision_threshold": val_threshold, "metrics": metrics, "is_active": name == best_cls, "risk_policy": policy if name == best_cls else None})
    for name, entry in reg.items():
        val_true = d["validation"]["seq_rul"] if name == "lstm" else d["validation"]["rul"]
        test_pred = predict_split(name, entry, d, "test", "regressor")
        test_preds["regression"][name] = test_pred
        vmask = val_true <= EOL_RUL
        metrics = {
            "validation": M.regression_metrics(val_true[vmask], entry["val_pred"][vmask]),
            "validation_all_rows": M.regression_metrics(val_true, entry["val_pred"]),
            "test": M.regression_metrics(d["test"]["rul"], test_pred),
        }
        version = f"{names[name]}-rul-fd001-v1"
        uri, checksum = save_artifact(version, entry["model"], {"version": version, "task": "rul", "algorithm": name, "params": entry["params"], "feature_schema": schema})
        report["regression"][name] = {"version": version, "params": entry["params"], **metrics, "selected": name == best_reg}
        registry.append({"version": version, "task": "rul", "dataset": "C-MAPSS FD001", "algorithm": name, "artifact_uri": uri, "checksum": checksum, "horizon_cycles": None, "params": entry["params"], "metrics": metrics, "is_active": name == best_reg, "risk_policy": None})

    # Uncertainty on the 100 official test engines (bootstrap over engines), and paired comparison vs baselines.
    y_test, rul_test, units = d["test"]["y"], d["test"]["rul"], d["test"]["units"]
    report["bootstrap_test"] = {
        "classification_pr_auc": {n: M.bootstrap_ci(units, lambda i, p=p: M.classification_metrics(y_test[i], p[i], 0.5)["pr_auc"]) for n, p in test_preds["classification"].items()},
        "regression_rmse": {n: M.bootstrap_ci(units, lambda i, p=p: M.regression_metrics(rul_test[i], p[i])["rmse"]) for n, p in test_preds["regression"].items()},
        "rmse_improvement_vs_baseline": {
            n: M.bootstrap_ci(units, lambda i, p=p: M.regression_metrics(rul_test[i], test_preds["regression"]["baseline"][i])["rmse"] - M.regression_metrics(rul_test[i], p[i])["rmse"])
            for n, p in test_preds["regression"].items() if n != "baseline"
        },
        "pr_auc_improvement_vs_logreg": {
            n: M.bootstrap_ci(units, lambda i, p=p: M.classification_metrics(y_test[i], p[i], 0.5)["pr_auc"] - M.classification_metrics(y_test[i], test_preds["classification"]["logreg"][i], 0.5)["pr_auc"])
            for n, p in test_preds["classification"].items() if n != "logreg"
        },
    }
    levels = risk_levels(test_preds["classification"][best_cls], test_preds["regression"][best_reg], policy)
    alert = levels != "LOW"
    report["risk_policy"] = {**policy, "test": {**M.classification_metrics(y_test, alert.astype(float), 0.5), "levels": pd.Series(levels).value_counts().to_dict()}}
    report["calibration_test"] = M.calibration_table(y_test, test_preds["classification"][best_cls])
    report["calibration_validation"] = M.calibration_table(y_val, p_val)
    report["selected"] = {"failure_30": best_cls, "rul": best_reg}
    report["lstm_history"] = {"classifier": cls["lstm"].get("history"), "regressor": reg["lstm"].get("history")}
    report["test_predictions"] = {
        "unit_id": units.tolist(), "true_rul": rul_test.tolist(), "label": y_test.tolist(),
        "proba": {k: v.tolist() for k, v in test_preds["classification"].items()},
        "rul": {k: v.tolist() for k, v in test_preds["regression"].items()},
    }

    ai = train_ai4i(data["ai4i"])
    registry.extend(ai.pop("registry"))
    report["ai4i"] = ai

    meta = {
        "trained_at": trained_at,
        "seed": SEED,
        "command": TRAIN_COMMAND,
        "rul_target_cap": RUL_CAP,
        "regression_selection": f"validation rows with true RUL <= {EOL_RUL} (official test label range)",
        "feature_schema": schema,
        "ai4i_feature_schema": {"version": AI4I_FEATURE_SCHEMA_VERSION, "features": AI4I_FEATURES},
        "raw_checksums": data["columns"]["raw_checksums"],
        "duration_seconds": round(time.time() - started, 1),
        "data_provenance": "NASA C-MAPSS FD001 (simulated turbofan degradation, public benchmark); UCI AI4I 2020 (synthetic, CC BY 4.0)",
    }
    (ARTIFACT_DIR / "registry.json").write_text(json.dumps(to_py({**meta, "models": registry}), indent=2))
    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    (METRICS_DIR / "training_report.json").write_text(json.dumps(to_py({**meta, **report}), indent=2))
    log.info("done in %.1fs", time.time() - started)
    return {"meta": meta, "report": report, "registry": registry, "d": d, "cls": cls, "reg": reg, "spec": spec, "policy": policy}


# ---------------------------------------------------------------- AI4I
def train_ai4i(df: pd.DataFrame) -> dict[str, Any]:
    split = split_ai4i(df)
    X = build_ai4i_features(df)[AI4I_FEATURES]
    y = df["machine_failure"].to_numpy()  # failure-mode columns (TWF..RNF) are outcomes: never inputs
    Xtr, ytr = X.loc[split["train"]], y[df.index.get_indexer(split["train"])]
    Xva, yva = X.loc[split["validation"]], y[df.index.get_indexer(split["validation"])]
    Xte, yte = X.loc[split["test"]], y[df.index.get_indexer(split["test"])]
    pos_weight = float((ytr == 0).sum() / (ytr == 1).sum())
    candidates = {
        "logreg": (logreg, grid(C=[0.1, 1.0, 10.0])),
        "random_forest": (rf_classifier, grid(min_samples_leaf=[1, 5], max_features=["sqrt", 0.5])),
        "xgboost": (lambda p: xgb_classifier(p, pos_weight), grid(max_depth=[3, 6], learning_rate=[0.05, 0.1], reg_lambda=[1.0, 10.0])),
    }
    out: dict[str, Any] = {"rows": {"train": len(Xtr), "validation": len(Xva), "test": len(Xte)}, "models": {}, "registry": []}
    best_name, best_score = None, -1.0
    fitted: dict[str, Any] = {}
    for name, (builder, params_grid) in candidates.items():
        best: dict[str, Any] | None = None
        for params in params_grid:
            model = builder(params).fit(Xtr, ytr)
            proba = model.predict_proba(Xva)[:, 1]
            score = M.classification_metrics(yva, proba, 0.5)["pr_auc"]
            if best is None or score > best["score"]:
                best = {"model": model, "params": params, "score": score, "val_proba": proba}
        assert best is not None
        fitted[name] = best
        if best["score"] > best_score:
            best_name, best_score = name, best["score"]
    trained_names = {"logreg": "logreg", "random_forest": "rf", "xgboost": "xgb"}
    for name, best in fitted.items():
        threshold = M.f1_optimal_threshold(yva, best["val_proba"])
        test_proba = best["model"].predict_proba(Xte)[:, 1]
        metrics = {"validation": M.classification_metrics(yva, best["val_proba"], threshold), "test": M.classification_metrics(yte, test_proba, threshold)}
        version = f"{trained_names[name]}-ai4i-v1"
        uri, checksum = save_artifact(version, best["model"], {"version": version, "task": "ai4i_failure", "algorithm": name, "params": best["params"], "feature_schema": {"version": AI4I_FEATURE_SCHEMA_VERSION, "features": AI4I_FEATURES}})
        out["models"][name] = {"version": version, "params": best["params"], **metrics, "selected": name == best_name}
        out["registry"].append({"version": version, "task": "ai4i_failure", "dataset": "UCI AI4I 2020", "algorithm": name, "artifact_uri": uri, "checksum": checksum, "horizon_cycles": None, "params": best["params"], "decision_threshold": threshold, "metrics": metrics, "is_active": name == best_name, "risk_policy": None})
    out["selected"] = best_name
    out["note"] = "LSTM is not applicable: AI4I rows are independent observations, not ordered sequences."
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    train_all()

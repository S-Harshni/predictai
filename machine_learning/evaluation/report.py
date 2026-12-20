"""Evaluation report: SHAP explanations, figures, a reactive-vs-predictive policy simulation and model_evaluation.md.

    python -m machine_learning.evaluation.report   # rebuild from saved artifacts (no retraining)

All results are on public simulated benchmark data. The policy simulation's costs are illustrative assumptions,
not measured savings.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.metrics import precision_recall_curve  # noqa: E402

from machine_learning.evaluation import metrics as M  # noqa: E402
from machine_learning.paths import ARTIFACT_DIR, FIGURES_DIR, REPORTS_DIR, ensure_backend_on_path  # noqa: E402
from machine_learning.preprocessing.etl import load_processed  # noqa: E402
from machine_learning.training.splits import SEED, split_engines  # noqa: E402

ensure_backend_on_path()
from app.predictions.features import HORIZON_CYCLES, FeatureSpec  # noqa: E402
from app.predictions.sequence_model import SequenceModel  # noqa: E402

log = logging.getLogger("report")
METRICS_DIR = REPORTS_DIR / "metrics"
COLORS = {"logreg": "#64748b", "random_forest": "#0d9488", "xgboost": "#2563eb", "lstm": "#c2410c", "baseline": "#94a3b8"}
LABEL = {"logreg": "Logistic regression", "random_forest": "Random forest", "xgboost": "XGBoost", "lstm": "LSTM", "baseline": "Median-life baseline"}

# Policy simulation assumptions (illustrative; documented in the report and docs/decisions).
SIM = {
    "lead_time_cycles": 5,  # cycles between raising an alert and the planned maintenance taking place
    "unplanned_downtime_hours": 72.0,
    "planned_downtime_hours": 16.0,
    "unplanned_repair_cost": 60000.0,
    "planned_repair_cost": 20000.0,
    "downtime_cost_per_hour": 1000.0,
}


def _load(version: str) -> Any:
    directory = ARTIFACT_DIR / version
    meta = json.loads((directory / "metadata.json").read_text())
    if meta["algorithm"] == "lstm":
        return SequenceModel.load(directory)
    return joblib.load(directory / meta["files"][0])


def reconstruct() -> dict[str, Any]:
    """Rebuild the evaluation inputs from processed data + saved artifacts (same seed, same split)."""
    from machine_learning.training.train import prepare_cmapss  # noqa: PLC0415

    data = load_processed()
    cols = data["columns"]["cmapss"]
    spec = FeatureSpec(sensors=tuple(cols["sensors"]), settings=tuple(cols["settings"]))
    split = split_engines(data["train"]["unit_id"].to_numpy())
    d = prepare_cmapss(data, spec, split)
    report = json.loads((METRICS_DIR / "training_report.json").read_text())
    registry = json.loads((ARTIFACT_DIR / "registry.json").read_text())
    names = {"logreg": "logreg", "random_forest": "rf", "xgboost": "xgb", "lstm": "lstm", "baseline": "baseline"}
    cls = {n: {"model": _load(f"{names[n]}-fd001-v1")} for n in ("logreg", "random_forest", "xgboost", "lstm")}
    reg = {n: {"model": _load(f"{names[n]}-rul-fd001-v1")} for n in ("baseline", "random_forest", "xgboost", "lstm")}
    policy = next(m["risk_policy"] for m in registry["models"] if m["task"] == "failure_30" and m["is_active"])
    return {"d": d, "spec": spec, "report": report, "cls": cls, "reg": reg, "policy": policy, "meta": {k: v for k, v in registry.items() if k != "models"}, "registry": registry["models"]}


# ---------------------------------------------------------------- explanations
def shap_importance(model: Any, X: Any, kind: str) -> dict[str, float]:
    """Mean |SHAP| per feature (TreeSHAP). Falls back to XGBoost's native pred_contribs if the shap package fails."""
    try:
        import shap  # noqa: PLC0415

        explainer = shap.TreeExplainer(model.named_steps["model"] if hasattr(model, "named_steps") else model)
        values = explainer.shap_values(X if not hasattr(model, "named_steps") else model.named_steps["impute"].transform(X), check_additivity=False)
        arr = np.asarray(values)
        if arr.ndim == 3:  # (n, features, classes) for sklearn classifiers
            arr = arr[:, :, 1]
        elif isinstance(values, list):
            arr = np.asarray(values[1])
    except Exception:
        import xgboost as xgb  # noqa: PLC0415

        arr = model.get_booster().predict(xgb.DMatrix(X), pred_contribs=True)[:, :-1]
    mean_abs = np.abs(arr).mean(axis=0)
    order = np.argsort(-mean_abs)
    return {X.columns[i]: round(float(mean_abs[i]), 6) for i in order[:20]}


def example_explanation(model: Any, row: Any) -> list[dict[str, Any]]:
    import xgboost as xgb  # noqa: PLC0415

    contrib = model.get_booster().predict(xgb.DMatrix(row), pred_contribs=True)[0]
    order = np.argsort(-np.abs(contrib[:-1]))[:8]
    return [{"feature": row.columns[i], "value": round(float(row.iloc[0, i]), 4), "contribution": round(float(contrib[i]), 4)} for i in order] + [{"feature": "(base value)", "contribution": round(float(contrib[-1]), 4)}]


# ---------------------------------------------------------------- policy simulation
def risk_levels(proba: np.ndarray, rul: np.ndarray, policy: dict[str, Any]) -> np.ndarray:
    crit = (proba >= policy["critical_probability"]) | (rul <= policy["critical_rul_cycles"])
    warn = (proba >= policy["warning_probability"]) | (rul <= policy["warning_rul_cycles"])
    return np.where(crit, "CRITICAL", np.where(warn, "WARNING", "LOW"))


def simulate(h: dict[str, Any], proba: np.ndarray, rul_pred: np.ndarray, policy: dict[str, Any], trigger: str, lead: int) -> dict[str, Any]:
    """Each held-out engine runs until either it fails (end of its trajectory) or planned maintenance happens
    `lead` cycles after the first alert at the trigger tier. Decisions use only data up to the current cycle."""
    levels = risk_levels(proba, rul_pred, policy)
    hit = np.isin(levels, ["CRITICAL"] if trigger == "CRITICAL" else ["CRITICAL", "WARNING"])
    engines = []
    for unit in np.unique(h["units"]):
        m = h["units"] == unit
        cycles, true_rul, alerts = h["cycle"][m], h["rul"][m], hit[m]
        life = int(cycles.max() + true_rul[cycles.argmax()])
        if alerts.any():
            first = int(np.argmax(alerts))
            remaining_at_alert = int(true_rul[first])
            if remaining_at_alert > lead:
                engines.append({"unit": int(unit), "outcome": "planned", "alert_cycle": int(cycles[first]), "wasted_cycles": remaining_at_alert - lead, "life": life})
                continue
            engines.append({"unit": int(unit), "outcome": "failed_before_maintenance", "alert_cycle": int(cycles[first]), "wasted_cycles": 0, "life": life})
        else:
            engines.append({"unit": int(unit), "outcome": "failed_no_alert", "alert_cycle": None, "wasted_cycles": 0, "life": life})
    return {"engines": engines, **_costs(engines)}


def _costs(engines: list[dict[str, Any]], unplanned_ratio: float | None = None) -> dict[str, Any]:
    s = SIM
    unplanned_cost = s["unplanned_repair_cost"] if unplanned_ratio is None else s["planned_repair_cost"] * unplanned_ratio
    failures = sum(e["outcome"] != "planned" for e in engines)
    planned = len(engines) - failures
    downtime = failures * s["unplanned_downtime_hours"] + planned * s["planned_downtime_hours"]
    cost = failures * unplanned_cost + planned * s["planned_repair_cost"] + downtime * s["downtime_cost_per_hour"]
    wasted = [e["wasted_cycles"] for e in engines if e["outcome"] == "planned"]
    return {"failures": failures, "planned": planned, "downtime_hours": downtime, "cost": cost, "mean_wasted_cycles": round(float(np.mean(wasted)), 1) if wasted else 0.0}


def policy_simulation(r: dict[str, Any]) -> dict[str, Any]:
    d, best_cls, best_reg = r["d"], r["report"]["selected"]["failure_30"], r["report"]["selected"]["rul"]
    h = d["policy_holdout"]
    proba = r["cls"][best_cls]["model"].predict_proba(h["X"])[:, 1]
    rul_pred = np.maximum(r["reg"][best_reg]["model"].predict(h["X"]), 0)
    n = len(np.unique(h["units"]))
    reactive_engines = [{"unit": int(u), "outcome": "failed_no_alert", "wasted_cycles": 0} for u in np.unique(h["units"])]
    reactive = _costs(reactive_engines)
    scenarios = {}
    for trigger in ("CRITICAL", "WARNING"):
        for lead in (0, 5, 10, 20):
            res = simulate(h, proba, rul_pred, r["policy"], trigger, lead)
            scenarios[f"{trigger.lower()}_lead{lead}"] = {k: v for k, v in res.items() if k != "engines"} | {"trigger": trigger, "lead_time_cycles": lead}
    main = simulate(h, proba, rul_pred, r["policy"], "CRITICAL", SIM["lead_time_cycles"])
    # Uncertainty: exact (Clopper-Pearson) 95% interval on the per-engine miss rate, propagated to downtime.
    # (A bootstrap collapses to a single value when every held-out engine has the same outcome.)
    from scipy.stats import beta  # noqa: PLC0415

    s = SIM
    k = main["failures"]
    miss_lo = 0.0 if k == 0 else float(beta.ppf(0.025, k, n - k + 1))
    miss_hi = 1.0 if k == n else float(beta.ppf(0.975, k + 1, n - k))

    def reduction(miss: float) -> float:
        return 1 - (miss * s["unplanned_downtime_hours"] + (1 - miss) * s["planned_downtime_hours"]) / s["unplanned_downtime_hours"]

    sensitivity = {f"unplanned_to_planned_cost_ratio_{k}": {"reactive": _costs(reactive_engines, k)["cost"], "predictive": _costs(main["engines"], k)["cost"]} for k in (1.5, 3.0, 5.0)}
    return {
        "engines": n,
        "split": "policy_holdout (training-file engines never used for fitting, selection or threshold tuning)",
        "models": {"failure_30": best_cls, "rul": best_reg},
        "assumptions": SIM,
        "reactive": reactive,
        "predictive": {k: v for k, v in main.items() if k != "engines"},
        "predictive_engines": main["engines"],
        "downtime_reduction": round(1 - main["downtime_hours"] / reactive["downtime_hours"], 4),
        "miss_rate_ci95": [round(miss_lo, 4), round(miss_hi, 4)],
        "downtime_reduction_ci95": [round(reduction(miss_hi), 4), round(reduction(miss_lo), 4)],
        "scenarios": scenarios,
        "cost_sensitivity": sensitivity,
    }


# ---------------------------------------------------------------- figures
def _save(fig: Any, name: str) -> str:
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / name, dpi=130)
    plt.close(fig)
    return f"figures/{name}"


def figures(r: dict[str, Any], shap_cls: dict[str, float], shap_reg: dict[str, float], sim: dict[str, Any]) -> dict[str, str]:
    d, rep = r["d"], r["report"]
    tp = rep["test_predictions"]
    y_test, rul_test = np.array(tp["label"]), np.array(tp["true_rul"])
    out = {}

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for name in ("logreg", "random_forest", "xgboost", "lstm"):
        model = r["cls"][name]["model"]
        val_p = model.predict(d["validation"]["seq"]) if name == "lstm" else model.predict_proba(d["validation"]["X"])[:, 1]
        val_y = d["validation"]["seq_y"] if name == "lstm" else d["validation"]["y"]
        for ax, (y, p, title) in zip(axes, ((val_y, val_p, "Validation engines (all cycles)"), (y_test, np.array(tp["proba"][name]), "Official test engines (last cycle)")), strict=True):
            prec, rec, _ = precision_recall_curve(y, p)
            ax.plot(rec, prec, color=COLORS[name], label=f"{LABEL[name]} (AP {M.classification_metrics(y, p, 0.5)['pr_auc']:.3f})", linewidth=1.6)
            ax.set_title(title, fontsize=10)
    for ax in axes:
        ax.set_xlabel("Recall")
        ax.set_ylabel("Precision")
        ax.set_ylim(0, 1.02)
        ax.legend(fontsize=8, loc="lower left")
        ax.grid(alpha=0.25)
    fig.suptitle(f"Failure within {HORIZON_CYCLES} cycles: precision-recall", fontsize=11)
    out["pr_curves"] = _save(fig, "pr_curves.png")

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    for ax, name in zip(axes, ("xgboost", "random_forest", "lstm"), strict=True):
        pred = np.array(tp["rul"][name])
        ax.scatter(rul_test, pred, s=14, color=COLORS[name], alpha=0.8)
        ax.plot([0, 150], [0, 150], color="#334155", linewidth=1, linestyle="--")
        rm = M.regression_metrics(rul_test, pred)
        ax.set_title(f"{LABEL[name]}: RMSE {rm['rmse']:.1f}, MAE {rm['mae']:.1f}", fontsize=10)
        ax.set_xlabel("True RUL (cycles)")
        ax.grid(alpha=0.25)
    axes[0].set_ylabel("Predicted RUL (cycles)")
    fig.suptitle("Remaining useful life on the 100 official test engines", fontsize=11)
    out["rul_scatter"] = _save(fig, "rul_test_scatter.png")

    fig, ax = plt.subplots(figsize=(5.2, 4.6))
    for split_name, table, color in (("validation", rep["calibration_validation"], "#2563eb"), ("test", rep["calibration_test"], "#c2410c")):
        ax.plot([t["mean_predicted"] for t in table], [t["observed_rate"] for t in table], marker="o", color=color, label=split_name)
    ax.plot([0, 1], [0, 1], linestyle="--", color="#334155", linewidth=1)
    ax.set_xlabel("Mean predicted probability")
    ax.set_ylabel("Observed failure rate")
    ax.set_title(f"Calibration: {LABEL[rep['selected']['failure_30']]}", fontsize=10)
    ax.legend(fontsize=8)
    ax.grid(alpha=0.25)
    out["calibration"] = _save(fig, "calibration.png")

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, (title, imp) in zip(axes, (("XGBoost failure classifier", shap_cls), ("XGBoost RUL regressor", shap_reg)), strict=True):
        items = list(imp.items())[:15][::-1]
        ax.barh([k for k, _ in items], [v for _, v in items], color="#2563eb")
        ax.set_title(f"{title}: mean |SHAP|", fontsize=10)
        ax.tick_params(axis="y", labelsize=7)
        ax.grid(alpha=0.25, axis="x")
    out["shap"] = _save(fig, "shap_importance.png")

    hist = rep.get("lstm_history") or {}
    if hist.get("classifier") and hist.get("regressor"):
        fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
        for ax, (title, h) in zip(axes, (("LSTM classifier (binary cross-entropy)", hist["classifier"]), ("LSTM RUL regressor (MSE, capped target)", hist["regressor"])), strict=True):
            ax.plot(h["loss"], label="train", color="#2563eb")
            ax.plot(h["val_loss"], label="validation", color="#c2410c")
            ax.set_title(title, fontsize=10)
            ax.set_xlabel("Epoch")
            ax.legend(fontsize=8)
            ax.grid(alpha=0.25)
        out["lstm"] = _save(fig, "lstm_training.png")

    h = d["policy_holdout"]
    unit = int(np.unique(h["units"])[0])
    m = h["units"] == unit
    best_cls, best_reg = rep["selected"]["failure_30"], rep["selected"]["rul"]
    p = r["cls"][best_cls]["model"].predict_proba(h["X"][m])[:, 1]
    rp = np.maximum(r["reg"][best_reg]["model"].predict(h["X"][m]), 0)
    fig, ax1 = plt.subplots(figsize=(9, 4))
    ax1.plot(h["cycle"][m], p, color="#c2410c", label="P(failure within 30 cycles)")
    ax1.axhline(r["policy"]["critical_probability"], color="#c2410c", linestyle=":", linewidth=1)
    ax1.axhline(r["policy"]["warning_probability"], color="#d97706", linestyle=":", linewidth=1)
    ax1.set_ylabel("Probability")
    ax1.set_xlabel("Cycle")
    ax2 = ax1.twinx()
    ax2.plot(h["cycle"][m], rp, color="#2563eb", label="Predicted RUL")
    ax2.plot(h["cycle"][m], h["rul"][m], color="#334155", linestyle="--", linewidth=1, label="True RUL")
    ax2.set_ylabel("Cycles")
    lines = ax1.get_legend_handles_labels()[0] + ax2.get_legend_handles_labels()[0]
    ax1.legend(lines, [ln.get_label() for ln in lines], fontsize=8, loc="center left")
    ax1.set_title(f"Held-out engine {unit}: point-in-time risk over its life", fontsize=10)
    out["trajectory"] = _save(fig, "engine_trajectory.png")

    fig, ax = plt.subplots(figsize=(8, 3.8))
    keys = [k for k in sim["scenarios"] if k.startswith("critical")] + [k for k in sim["scenarios"] if k.startswith("warning")]
    labels = ["reactive"] + [f"{sim['scenarios'][k]['trigger'].title()}\nlead {sim['scenarios'][k]['lead_time_cycles']}" for k in keys]
    values = [sim["reactive"]["downtime_hours"]] + [sim["scenarios"][k]["downtime_hours"] for k in keys]
    ax.bar(labels, values, color=["#94a3b8"] + ["#2563eb"] * 4 + ["#0d9488"] * 4)
    ax.set_ylabel("Total downtime hours (simulated)")
    ax.set_title(f"Policy simulation on {sim['engines']} held-out engines (illustrative assumptions)", fontsize=10)
    ax.tick_params(axis="x", labelsize=7)
    ax.grid(alpha=0.25, axis="y")
    out["policy"] = _save(fig, "policy_simulation.png")
    return out


# ---------------------------------------------------------------- markdown
def _fmt(v: Any, digits: int = 3) -> str:
    return "n/a" if v is None else (f"{v:.{digits}f}" if isinstance(v, float) else str(v))


def write_markdown(r: dict[str, Any], shap_cls: dict[str, float], shap_reg: dict[str, float], example: list[dict[str, Any]], sim: dict[str, Any], figs: dict[str, str]) -> None:
    rep, meta, pol = r["report"], r["meta"], r["policy"]
    b = rep["bootstrap_test"]
    lines = [
        "# Model evaluation",
        "",
        f"Generated by `{meta.get('command', 'python scripts/train.py')}` on {meta['trained_at']} (seed {meta.get('seed', SEED)}).",
        "Data: NASA C-MAPSS FD001, a **public simulated** turbofan degradation benchmark, and UCI AI4I 2020, a **synthetic** dataset.",
        "These are not measurements from a real plant.",
        "",
        "## Protocol",
        "",
        f"- The 100 training-file engines are split by engine (seed {SEED}): {len(rep['split']['train'])} train, {len(rep['split']['validation'])} validation, and {len(rep['split']['policy_holdout'])} policy hold-out. No engine appears in two splits.",
        f"- Row counts: {rep['rows']['train']} train, {rep['rows']['validation']} validation, and {rep['rows']['policy_holdout']} policy hold-out. These are point-in-time feature rows (one per cycle, from cycle 30 on).",
        "- **Model selection** uses validation engines only: PR-AUC for classification, and RMSE for RUL on rows whose true RUL ≤ 150 (the official test-label range). **Thresholds and the risk policy** are also tuned on validation engines.",
        "- The **official test set** is the last observed cycle of each of the 100 `test_FD001` engines, with ground truth from `RUL_FD001`. It is scored once, after selection.",
        f"- Label: `failure_30` = true RUL ≤ {HORIZON_CYCLES} cycles. The RUL target is capped at {meta['rul_target_cap']} cycles for training (piecewise-linear degradation assumption), but evaluation uses the **uncapped** true RUL.",
        f"- {rep['feature_count']} features: lags (1/5/10/20), rolling mean/std/min/max (5/10/30), first difference, 10- and 30-cycle slopes, and operating settings. The LSTM uses 30-cycle windows of the raw sensors.",
        "- Uncertainty: 95% bootstrap intervals over test engines (1,000 resamples).",
        "",
        f"## Failure within {HORIZON_CYCLES} cycles",
        "",
        "| Model | Val PR-AUC | Test PR-AUC | Test ROC-AUC | Test precision | Test recall | Test F1 | Test Brier | Threshold (from val) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, v in rep["classification"].items():
        t = v["test"]
        sel = " **(selected)**" if v["selected"] else ""
        lines.append(f"| {LABEL[name]}{sel} | {_fmt(v['validation']['pr_auc'])} | {_fmt(t['pr_auc'])} | {_fmt(t['roc_auc'])} | {_fmt(t['precision'])} | {_fmt(t['recall'])} | {_fmt(t['f1'])} | {_fmt(t['brier'], 4)} | {_fmt(t['threshold'])} |")
    n_pos = int(np.sum(rep["test_predictions"]["label"]))
    lines += [
        "",
        f"The test set has only {n_pos} positive engines out of 100, so test PR-AUC is coarse. Bootstrap 95% intervals for test PR-AUC:",
        "",
        *[f"- {LABEL[n]}: {ci['low']:.3f} to {ci['high']:.3f}" for n, ci in b["classification_pr_auc"].items()],
        "",
        "Difference in test PR-AUC against logistic regression (95% bootstrap interval; an interval that includes 0 means no demonstrated difference):",
        "",
        *[f"- {LABEL[n]}: {ci['low']:+.3f} to {ci['high']:+.3f}" for n, ci in b["pr_auc_improvement_vs_logreg"].items()],
        "",
        "Logistic regression had the best validation PR-AUC, so it was selected. On this benchmark, the more complex models do **not** show a demonstrated advantage for the 30-cycle failure label.",
        "",
        f"![Precision-recall]({figs['pr_curves']})",
        "",
        "## Remaining useful life",
        "",
        "| Model | Val RMSE (RUL ≤ 150) | Test MAE | Test RMSE | Test R² | Test NASA score |",
        "|---|---|---|---|---|---|",
    ]
    for name, v in rep["regression"].items():
        t = v["test"]
        sel = " **(selected)**" if v["selected"] else ""
        lines.append(f"| {LABEL[name]}{sel} | {_fmt(v['validation']['rmse'], 2)} | {_fmt(t['mae'], 2)} | {_fmt(t['rmse'], 2)} | {_fmt(t['r2'])} | {_fmt(t['nasa_score'], 1)} |")
    lines += [
        "",
        "The NASA score is asymmetric: late predictions are penalized more than early ones, and lower is better.",
        "",
        "Test RMSE improvement over the median-life baseline (95% bootstrap interval, in cycles):",
        "",
        *[f"- {LABEL[n]}: {ci['low']:.1f} to {ci['high']:.1f}" for n, ci in b["rmse_improvement_vs_baseline"].items()],
        "",
        f"![RUL scatter]({figs['rul_scatter']})",
        "",
        "## Risk policy",
        "",
        "Tuned on validation engines. CRITICAL is the lowest probability threshold reaching 95% precision. WARNING is the most selective threshold that still catches 98% of engines failing within the horizon. RUL cut-offs come from the same rules applied to predicted RUL.",
        "",
        f"- **CRITICAL** if P ≥ {pol['critical_probability']:.3f} or predicted RUL ≤ {pol['critical_rul_cycles']:.1f} cycles",
        f"- **WARNING** if P ≥ {pol['warning_probability']:.3f} or predicted RUL ≤ {pol['warning_rul_cycles']:.1f} cycles",
        "- otherwise **LOW**",
        "",
        f"On the test engines, treating any non-LOW level as an alert gives precision {rep['risk_policy']['test']['precision']:.3f} and recall {rep['risk_policy']['test']['recall']:.3f}. Level counts: {rep['risk_policy']['test']['levels']}.",
        "",
        f"![Calibration]({figs['calibration']})",
        "",
        "## Explainability (SHAP)",
        "",
        "Global importance is the mean |SHAP value| (TreeSHAP) on the policy hold-out rows. The API returns per-prediction contributions: native SHAP for tree models, and coefficient × standardized value for logistic regression.",
        "",
        "Top features for the XGBoost failure classifier: " + ", ".join(f"`{k}`" for k in list(shap_cls)[:8]) + ".",
        "Top features for the XGBoost RUL regressor: " + ", ".join(f"`{k}`" for k in list(shap_reg)[:8]) + ".",
        "",
        "Example explanation for the riskiest held-out row, from the XGBoost classifier, in log-odds contributions:",
        "",
        "| Feature | Value | Contribution |",
        "|---|---|---|",
        *[f"| `{e['feature']}` | {_fmt(e.get('value'))} | {e['contribution']:+.3f} |" for e in example],
        "",
        f"![SHAP]({figs['shap']})",
        "",
    ]
    if "lstm" in figs:
        lines += ["## LSTM training", "", "Early stopping restored the best weights (validation loss).", "", f"![LSTM]({figs['lstm']})", ""]
    s = sim["assumptions"]
    lines += [
        "## Reactive vs predictive maintenance (simulation)",
        "",
        f"**Simulated, not measured.** This uses the {sim['engines']} policy hold-out engines, which were never used for fitting, selection or threshold tuning, with the selected models.",
        "",
        "- **Reactive:** every engine runs until it fails.",
        f"- **Predictive:** planned maintenance happens {s['lead_time_cycles']} cycles after the first CRITICAL alert. If the engine fails before then, it counts as a failure.",
        f"- **Cost and downtime assumptions** (illustrative): unplanned failure {s['unplanned_downtime_hours']:.0f} h downtime plus ${s['unplanned_repair_cost']:,.0f}; planned maintenance {s['planned_downtime_hours']:.0f} h plus ${s['planned_repair_cost']:,.0f}; downtime ${s['downtime_cost_per_hour']:,.0f}/h.",
        "",
        "| Policy | Failures | Planned | Downtime h | Cost | Mean unused life (cycles) |",
        "|---|---|---|---|---|---|",
        f"| Reactive | {sim['reactive']['failures']} | {sim['reactive']['planned']} | {sim['reactive']['downtime_hours']:.0f} | ${sim['reactive']['cost']:,.0f} | 0 |",
        f"| Predictive (CRITICAL, lead {s['lead_time_cycles']}) | {sim['predictive']['failures']} | {sim['predictive']['planned']} | {sim['predictive']['downtime_hours']:.0f} | ${sim['predictive']['cost']:,.0f} | {sim['predictive']['mean_wasted_cycles']} |",
        "",
        f"Simulated downtime reduction: **{sim['downtime_reduction']:.0%}**. {sim['predictive']['failures']} of {sim['engines']} engines failed before maintenance. The exact 95% interval on the miss rate is {sim['miss_rate_ci95'][0]:.0%} to {sim['miss_rate_ci95'][1]:.0%}, which gives a downtime reduction of {sim['downtime_reduction_ci95'][0]:.0%} to {sim['downtime_reduction_ci95'][1]:.0%} under the same assumptions. This comes from {sim['engines']} simulated engines, so it is not evidence of a real-world reduction.",
        "",
        "Sensitivity to lead time and trigger tier:",
        "",
        "| Scenario | Failures | Downtime h | Mean unused life |",
        "|---|---|---|---|",
        *[f"| {v['trigger'].title()} alert, lead {v['lead_time_cycles']} | {v['failures']} | {v['downtime_hours']:.0f} | {v['mean_wasted_cycles']} |" for v in sim["scenarios"].values()],
        "",
        "Sensitivity to the cost ratio (unplanned/planned repair cost):",
        "",
        *[f"- ratio {k.rsplit('_', 1)[-1]}: reactive ${v['reactive']:,.0f} vs predictive ${v['predictive']:,.0f}" for k, v in sim["cost_sensitivity"].items()],
        "",
        f"![Policy simulation]({figs['policy']})",
        "",
        f"![Trajectory]({figs['trajectory']})",
        "",
        "## AI4I 2020 (current-failure classifier)",
        "",
        "This is a separate tabular task on independent observations. Because rows are not ordered sequences, an LSTM does not apply. The split is stratified 70/15/15, and the failure-mode flags (TWF/HDF/PWF/OSF/RNF) are excluded from the inputs because they are outcomes.",
        "",
        "| Model | Val PR-AUC | Test PR-AUC | Test ROC-AUC | Test precision | Test recall | Test F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, v in rep["ai4i"]["models"].items():
        t = v["test"]
        sel = " **(selected)**" if v["selected"] else ""
        lines.append(f"| {LABEL[name]}{sel} | {_fmt(v['validation']['pr_auc'])} | {_fmt(t['pr_auc'])} | {_fmt(t['roc_auc'])} | {_fmt(t['precision'])} | {_fmt(t['recall'])} | {_fmt(t['f1'])} |")
    lines += [
        "",
        "## Limitations",
        "",
        "- FD001 has a single operating condition and a single fault mode. Results do not transfer to other fleets, other C-MAPSS subsets, or real equipment without retraining and validation.",
        "- The official test set has 100 engines, with only a few positives for the 30-cycle label, so intervals are wide.",
        "- RUL predictions above the 125-cycle cap are not meaningful. The model is designed to be accurate near end of life.",
        "- The policy simulation uses illustrative costs and a fixed lead time. Managers approve real maintenance decisions; recommendations are decision support, not safety-certified controls.",
        "",
    ]
    (REPORTS_DIR / "model_evaluation.md").write_text("\n".join(lines))


def build(result: dict[str, Any] | None = None) -> None:
    r = result if result is not None else reconstruct()
    if "report" not in r or "selected" not in r["report"]:
        r["report"] = json.loads((METRICS_DIR / "training_report.json").read_text())
    h = r["d"]["policy_holdout"]
    shap_cls = shap_importance(r["cls"]["xgboost"]["model"], h["X"], "classifier")
    shap_reg = shap_importance(r["reg"]["xgboost"]["model"], h["X"], "regressor")
    risk = r["cls"]["xgboost"]["model"].predict_proba(h["X"])[:, 1]
    example = example_explanation(r["cls"]["xgboost"]["model"], h["X"].iloc[[int(np.argmax(risk))]])
    sim = policy_simulation(r)
    figs = figures(r, shap_cls, shap_reg, sim)
    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    (METRICS_DIR / "shap_importance.json").write_text(json.dumps({"xgboost_failure_30": shap_cls, "xgboost_rul": shap_reg, "example_explanation": example}, indent=2))
    (METRICS_DIR / "policy_simulation.json").write_text(json.dumps(sim, indent=2, default=float))
    write_markdown(r, shap_cls, shap_reg, example, sim, figs)
    log.info("report written: reports/model_evaluation.md (%d figures)", len(figs))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    build()

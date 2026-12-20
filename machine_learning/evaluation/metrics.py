"""Classification and regression metrics, threshold selection, calibration and grouped bootstrap."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_curve,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
)


def nasa_score(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """PHM08 asymmetric score: late predictions (d > 0) are penalised more than early ones."""
    d = np.asarray(y_pred, dtype=float) - np.asarray(y_true, dtype=float)
    return float(np.sum(np.where(d < 0, np.exp(-d / 13.0) - 1, np.exp(d / 10.0) - 1)))


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "r2": float(r2_score(y_true, y_pred)),
        "nasa_score": nasa_score(y_true, y_pred),
        "n": int(len(y_true)),
    }


def classification_metrics(y_true: np.ndarray, proba: np.ndarray, threshold: float) -> dict[str, float]:
    y_true = np.asarray(y_true).astype(int)
    proba = np.asarray(proba, dtype=float)
    pred = (proba >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, pred, labels=[0, 1]).ravel()
    has_both = len(np.unique(y_true)) == 2
    return {
        "threshold": float(threshold),
        "precision": float(precision_score(y_true, pred, zero_division=0)),
        "recall": float(recall_score(y_true, pred, zero_division=0)),
        "f1": float(f1_score(y_true, pred, zero_division=0)),
        "pr_auc": float(average_precision_score(y_true, proba)) if has_both else float("nan"),
        "roc_auc": float(roc_auc_score(y_true, proba)) if has_both else float("nan"),
        "brier": float(brier_score_loss(y_true, proba)),
        "tp": int(tp),
        "fp": int(fp),
        "tn": int(tn),
        "fn": int(fn),
        "positive_rate": float(y_true.mean()),
        "n": int(len(y_true)),
    }


def f1_optimal_threshold(y_true: np.ndarray, proba: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(y_true, proba)
    f1 = np.where(precision + recall > 0, 2 * precision * recall / np.maximum(precision + recall, 1e-12), 0)
    best = int(np.argmax(f1[:-1])) if len(thresholds) else 0
    return float(thresholds[best]) if len(thresholds) else 0.5


def precision_threshold(y_true: np.ndarray, proba: np.ndarray, min_precision: float) -> float | None:
    """Smallest threshold whose precision reaches min_precision (None if never reached)."""
    precision, _, thresholds = precision_recall_curve(y_true, proba)
    ok = np.where(precision[:-1] >= min_precision)[0]
    return float(thresholds[ok[0]]) if len(ok) else None


def recall_threshold(y_true: np.ndarray, proba: np.ndarray, min_recall: float) -> float:
    """Largest threshold whose recall still reaches min_recall (the most selective early-warning cut-off)."""
    _, recall, thresholds = precision_recall_curve(y_true, proba)
    ok = np.where(recall[:-1] >= min_recall)[0]
    return float(thresholds[ok[-1]]) if len(ok) else float(thresholds[0])


def calibration_table(y_true: np.ndarray, proba: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(proba, edges[1:-1]), 0, bins - 1)
    table = []
    for b in range(bins):
        mask = idx == b
        if mask.any():
            table.append(
                {
                    "bin_low": float(edges[b]),
                    "bin_high": float(edges[b + 1]),
                    "mean_predicted": float(np.mean(proba[mask])),
                    "observed_rate": float(np.mean(np.asarray(y_true)[mask])),
                    "count": int(mask.sum()),
                }
            )
    return table


def bootstrap_ci(
    groups: np.ndarray,
    statistic: Callable[[np.ndarray], float],
    n_resamples: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    """Percentile CI resampling whole groups (engines), so correlated rows of one engine stay together.

    `statistic` receives an index array into the original rows.
    """
    rng = np.random.default_rng(seed)
    unique = np.unique(groups)
    positions = {g: np.flatnonzero(groups == g) for g in unique}
    stats = []
    for _ in range(n_resamples):
        sample = rng.choice(unique, size=len(unique), replace=True)
        idx = np.concatenate([positions[g] for g in sample])
        value = statistic(idx)
        if np.isfinite(value):
            stats.append(value)
    arr = np.asarray(stats)
    return {"low": float(np.percentile(arr, 2.5)), "high": float(np.percentile(arr, 97.5)), "resamples": int(len(arr))}

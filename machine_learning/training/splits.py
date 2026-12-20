"""Leakage-safe splits.

C-MAPSS: split TRAINING ENGINES (not rows) before any fitting: 70 train / 15 validation / 15 policy-simulation
holdout. The official test engines (test_FD001 + RUL_FD001) stay untouched until the final evaluation.
AI4I: rows are independent observations (row order is not a time series), so a stratified random split is used.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

SEED = 42


def split_engines(unit_ids: np.ndarray, seed: int = SEED) -> dict[str, list[int]]:
    units = np.array(sorted(np.unique(unit_ids)))
    rng = np.random.default_rng(seed)
    shuffled = rng.permutation(units)
    n = len(units)
    n_train = int(round(n * 0.70))
    n_val = int(round(n * 0.15))
    return {
        "train": sorted(int(u) for u in shuffled[:n_train]),
        "validation": sorted(int(u) for u in shuffled[n_train : n_train + n_val]),
        "policy_holdout": sorted(int(u) for u in shuffled[n_train + n_val :]),
    }


def split_ai4i(df: pd.DataFrame, seed: int = SEED) -> dict[str, pd.Index]:
    idx_train, idx_rest = train_test_split(df.index, test_size=0.30, stratify=df["machine_failure"], random_state=seed)
    idx_val, idx_test = train_test_split(idx_rest, test_size=0.50, stratify=df.loc[idx_rest, "machine_failure"], random_state=seed)
    return {"train": pd.Index(idx_train), "validation": pd.Index(idx_val), "test": pd.Index(idx_test)}

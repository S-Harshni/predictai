"""Simple, documented baseline models (persisted with joblib, so they live in the importable backend package)."""

from __future__ import annotations

import numpy as np
import pandas as pd


class MedianLifeRulBaseline:
    """RUL baseline: median run-to-failure length of the training engines minus the current cycle (floored at 0).

    It uses only the current cycle, so it shows how much the sensor-based models add.
    """

    def __init__(self) -> None:
        self.median_life_: float | None = None

    def fit(self, lives: np.ndarray) -> MedianLifeRulBaseline:
        self.median_life_ = float(np.median(np.asarray(lives, dtype=float)))
        return self

    def predict(self, features: pd.DataFrame) -> np.ndarray:
        if self.median_life_ is None:
            raise RuntimeError("baseline is not fitted")
        return np.maximum(self.median_life_ - features["cycle"].to_numpy(dtype=float), 0.0)

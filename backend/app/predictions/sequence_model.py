"""LSTM sequence models (Keras) with their training-fitted input scaler.

TensorFlow is imported lazily so processes that never serve an LSTM do not pay its start-up cost.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np


class SequenceModel:
    def __init__(self, keras_model: Any, mean: np.ndarray, scale: np.ndarray, kind: str, rul_cap: float | None = None):
        self.model = keras_model
        self.mean = mean.astype(np.float32)
        self.scale = scale.astype(np.float32)
        self.kind = kind  # "classifier" | "regressor"
        self.rul_cap = rul_cap

    def transform(self, windows: np.ndarray) -> np.ndarray:
        return ((windows - self.mean) / self.scale).astype(np.float32)

    def predict(self, windows: np.ndarray) -> np.ndarray:
        out = np.asarray(self.model.predict(self.transform(windows), verbose=0, batch_size=1024)).reshape(-1)
        if self.kind == "regressor":
            out = np.maximum(out, 0.0)  # documented: negative RUL estimates are clipped at zero
        return out

    def save(self, directory: Path) -> list[Path]:
        directory.mkdir(parents=True, exist_ok=True)
        model_path = directory / "model.keras"
        self.model.save(model_path)
        scaler_path = directory / "scaler.npz"
        np.savez(scaler_path, mean=self.mean, scale=self.scale, kind=np.array(self.kind), rul_cap=np.array(self.rul_cap if self.rul_cap is not None else -1.0))
        return [model_path, scaler_path]

    @classmethod
    def load(cls, directory: Path) -> SequenceModel:
        import tensorflow as tf  # noqa: PLC0415 - heavy import on demand

        model = tf.keras.models.load_model(directory / "model.keras", compile=False)
        data = np.load(directory / "scaler.npz")
        cap = float(data["rul_cap"])
        return cls(model, data["mean"], data["scale"], str(data["kind"]), cap if cap >= 0 else None)

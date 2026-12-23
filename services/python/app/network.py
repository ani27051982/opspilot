# Author: Animesh Kumar Dubey
"""A small neural network in NumPy, and its file format.

PyTorch trains it (app/training); serving only multiplies a few matrices, so the serving image has no
PyTorch. A test checks that both give the same numbers.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass(frozen=True)
class Network:
    """Inputs are scaled, every layer but the last ends in ReLU, and the last one is linear."""

    layers: list[tuple[np.ndarray, np.ndarray]]
    mean: np.ndarray
    scale: np.ndarray
    about: dict[str, Any] = field(default_factory=dict)

    def __call__(self, inputs: np.ndarray) -> np.ndarray:
        values = (inputs - self.mean) / self.scale
        for weights, bias in self.layers[:-1]:
            values = np.maximum(values @ weights.T + bias, 0.0)
        weights, bias = self.layers[-1]
        return values @ weights.T + bias

    def to_bytes(self) -> bytes:
        arrays = {"mean": self.mean, "scale": self.scale}
        for i, (weights, bias) in enumerate(self.layers):
            arrays |= {f"w{i}": weights, f"b{i}": bias}
        file = io.BytesIO()
        about = np.frombuffer(json.dumps(self.about, sort_keys=True).encode(), dtype=np.uint8)
        np.savez(file, about=about, **arrays)
        return file.getvalue()

    @classmethod
    def from_bytes(cls, content: bytes) -> Network:
        # No pickled objects: a model file can only hold numbers.
        with np.load(io.BytesIO(content), allow_pickle=False) as data:
            count = sum(1 for name in data.files if name.startswith("w"))
            return cls(
                layers=[(data[f"w{i}"], data[f"b{i}"]) for i in range(count)],
                mean=data["mean"],
                scale=data["scale"],
                about=json.loads(data["about"].tobytes()),
            )

# Author: Animesh Kumar Dubey
"""The anomaly model: does the last five minutes of a service look like an ordinary five minutes?

It is an autoencoder. It learned to write down an ordinary window in a few numbers and to draw it again
from them. A window that it cannot draw is unlike anything ordinary. PyTorch trains it
(app/training/anomaly.py); here it runs in NumPy. No label of a past incident is needed, and the
signals that it drew worst are the reason it gives.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from app.network import Network
from app.observations import Observations

STEP_SECONDS, STEPS = 15, 20
FEATURES = ("request_rate", "error_rate", "latency_p95_ms", "cpu", "memory", "pool_usage", "queue_lag")
SHARES = {"error_rate": 0.02, "cpu": 0.5, "memory": 0.5, "pool_usage": 0.5}
FILES = Path(__file__).parent.parent / "models"
NAMES = {
    "request_rate": "traffic", "error_rate": "failing requests", "latency_p95_ms": "response time",
    "cpu": "processor", "memory": "memory", "pool_usage": "database connections", "queue_lag": "waiting messages",
}  # fmt: skip


def window(values: Mapping[str, Sequence[float]], usual: Mapping[str, float]) -> np.ndarray:
    """One row of STEPS times FEATURES numbers, each near 0 on an ordinary day.

    Rates and times are compared with the usual value of this very service, so one model fits all.
    """
    rows = []
    for name in FEATURES:
        series = np.asarray(values[name], dtype=np.float64)
        if name in SHARES:
            rows.append((series - usual[name]) / SHARES[name])
        elif name == "queue_lag":
            rows.append(np.log1p(np.maximum(series, 0)) / 8)
        else:
            rows.append(np.log2(np.maximum(series, 1e-3) / max(usual[name], 1e-3)))
    return np.clip(np.stack(rows), -4, 4).T.reshape(-1).astype(np.float32)


@dataclass(frozen=True)
class Verdict:
    score: float  # 1 is the border: ordinary windows stay below it
    reasons: list[str]

    @property
    def unusual(self) -> bool:
        return self.score >= 1


class AnomalyModel:
    def __init__(self, network: Network) -> None:
        self.network = network
        self.border = network.about["border"]

    @classmethod
    def load(cls, folder: Path = FILES) -> AnomalyModel:
        return cls(Network.from_bytes((folder / "anomaly.npz").read_bytes()))

    @property
    def label(self) -> str:
        return f"anomaly:{self.network.about['version']}"

    def errors(self, windows: np.ndarray) -> np.ndarray:
        """For each window how badly each signal was drawn."""
        apart = (self.network(windows) - windows) ** 2
        return apart.reshape(len(windows), STEPS, len(FEATURES)).mean(axis=1)

    def judge(self, windows: np.ndarray) -> list[Verdict]:
        verdicts = []
        for errors in self.errors(windows):
            total = float(errors.sum())
            worst = [NAMES[FEATURES[i]] for i in np.argsort(-errors) if errors[i] >= total * 0.2]
            verdicts.append(Verdict(round(total / self.border, 3), worst))
        return verdicts


def report(folder: Path = FILES) -> dict:
    return json.loads((folder / "anomaly.json").read_text())


class Watch:
    """Builds the windows from what was observed."""

    def __init__(self, store: Observations, model: AnomalyModel) -> None:
        self.store, self.model = store, model

    def look(self, tenant: str, service: str, at: datetime) -> Verdict | None:
        """None while the service is too new to know what is usual."""
        since = at - timedelta(seconds=STEP_SECONDS * (STEPS + 1))
        seen = self.store.series(tenant, service, FEATURES, since, at, STEP_SECONDS)
        lines = {name: [value for _, value in points][-STEPS:] for name, points in seen.items()}
        before = self.store.series(tenant, service, FEATURES, at - timedelta(hours=2), since, 60)
        earlier = {name: [value for _, value in points] for name, points in before.items()}
        if any(len(line) < STEPS for line in lines.values()) or any(len(line) < 5 for line in earlier.values()):
            return None
        usual = {name: float(np.median(line)) for name, line in earlier.items()}
        return self.model.judge(window(lines, usual)[None])[0]

# Author: Animesh Kumar Dubey
"""Made-up signals to train the anomaly model with, and made-up trouble to test it with.

The signals follow simple rules: more traffic means more work, more work means slower answers. This is
a second description of a service, written apart from the sandbox, so the end-to-end check on the
sandbox says something about the model and not about a shared formula.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from app.anomaly import FEATURES, STEPS, window

HISTORY = 80
Signals = dict[str, np.ndarray]


def ordinary(rng: np.random.Generator, length: int = HISTORY + STEPS) -> Signals:
    """One service on an ordinary day, with slow waves of traffic, noise and small harmless bumps."""
    base = np.exp(rng.uniform(np.log(20), np.log(1500)))
    time = np.arange(length)
    wave = 1 + rng.uniform(0, 0.25) * np.sin(2 * np.pi * (time / rng.uniform(120, 900) + rng.uniform()))
    traffic = wave * (1 + np.cumsum(rng.normal(0, 0.006, length)).clip(-0.3, 0.3))
    if rng.random() < 0.3:  # a short, harmless rush
        start = rng.integers(0, length - 5)
        traffic[start : start + 5] *= rng.uniform(1.1, 1.35)
    cpu = rng.uniform(0.2, 0.55) * traffic
    slower = 1 + np.maximum(cpu - 0.6, 0) * 1.5
    noise = lambda size: rng.normal(1, size, length)  # noqa: E731
    return {
        "request_rate": base * traffic * noise(0.04),
        "error_rate": np.maximum(rng.uniform(0.0005, 0.006) * noise(0.3), 0),
        "latency_p95_ms": np.exp(rng.uniform(np.log(5), np.log(400))) * slower * noise(rng.uniform(0.03, 0.1)),
        "cpu": np.clip(cpu * noise(0.04), 0, 1),
        "memory": np.clip(rng.uniform(0.25, 0.6) + np.cumsum(rng.normal(0, 0.001, length)), 0, 1),
        "pool_usage": np.clip(rng.uniform(0.1, 0.5) * traffic * noise(0.05), 0, 1),
        "queue_lag": np.maximum(rng.normal(0, 20, length), 0) if rng.random() < 0.3 else np.zeros(length),
    }


def _ramp(rng: np.random.Generator) -> np.ndarray:
    """0 before the trouble and 1 once it is there, somewhere in the window."""
    start = rng.integers(2, STEPS - 5)
    return np.clip((np.arange(STEPS) - start + 1) / rng.integers(1, 4), 0, 1)


def _slow_and_failing(s: Signals, r: np.ndarray, rng: np.random.Generator) -> None:
    s["latency_p95_ms"][-STEPS:] *= 1 + r * rng.uniform(2, 7)
    s["error_rate"][-STEPS:] += r * rng.uniform(0.03, 0.3)


def _pool(s: Signals, r: np.ndarray, rng: np.random.Generator) -> None:
    s["pool_usage"][-STEPS:] = np.maximum(s["pool_usage"][-STEPS:], r)
    s["latency_p95_ms"][-STEPS:] *= 1 + r * rng.uniform(1.5, 5)


def _leak(s: Signals, r: np.ndarray, rng: np.random.Generator) -> None:
    s["memory"][-STEPS:] = np.clip(s["memory"][-STEPS:] + np.linspace(0, rng.uniform(0.35, 0.6), STEPS), 0, 1)


def _rush(s: Signals, r: np.ndarray, rng: np.random.Generator) -> None:
    s["request_rate"][-STEPS:] *= 1 + r * rng.uniform(1.5, 4)
    s["cpu"][-STEPS:] = np.maximum(s["cpu"][-STEPS:], r * 0.97)
    s["latency_p95_ms"][-STEPS:] *= 1 + r * rng.uniform(1, 4)


def _backlog(s: Signals, r: np.ndarray, rng: np.random.Generator) -> None:
    s["queue_lag"][-STEPS:] += np.cumsum(r) * rng.uniform(500, 5000)


def _silence(s: Signals, r: np.ndarray, rng: np.random.Generator) -> None:
    s["request_rate"][-STEPS:] *= 1 - r * rng.uniform(0.9, 1)


TROUBLE: dict[str, Callable[[Signals, np.ndarray, np.random.Generator], None]] = {
    "slow and failing": _slow_and_failing,
    "no connections left": _pool,
    "memory leak": _leak,
    "rush of traffic": _rush,
    "growing backlog": _backlog,
    "no traffic": _silence,
}


def _windows(signals: Signals) -> np.ndarray:
    usual = {name: float(np.median(signals[name][:-STEPS])) for name in FEATURES}
    return window({name: signals[name][-STEPS:] for name in FEATURES}, usual)


def ordinary_windows(count: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.stack([_windows(ordinary(rng)) for _ in range(count)])


def troubled_windows(kind: str, count: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    found = []
    for _ in range(count):
        signals = ordinary(rng)
        TROUBLE[kind](signals, _ramp(rng), rng)
        found.append(_windows(signals))
    return np.stack(found)

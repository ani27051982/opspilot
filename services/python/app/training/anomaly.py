# Author: Animesh Kumar Dubey
"""Trains the anomaly model with PyTorch and writes models/anomaly.npz with its report.

    python -m app.training.anomaly

It stops with an error when the new version is not good enough, and CI runs it to show that the model
in the repository can be made again.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import torch
from torch import nn

from app.anomaly import FEATURES, FILES, STEPS, AnomalyModel
from app.network import Network
from app.synthetic import TROUBLE, ordinary_windows, troubled_windows

VERSION = 1
SIZES = [STEPS * len(FEATURES), 64, 12, 64, STEPS * len(FEATURES)]
FALSE_ALARMS = 0.002  # of ordinary windows, on the ones that set the border
NEEDED = {"falseAlarms": 0.01, "found": 0.95}


def as_module(sizes: list[int]) -> nn.Sequential:
    layers: list[nn.Module] = []
    for i, (before, after) in enumerate(zip(sizes, sizes[1:], strict=False)):
        layers += [nn.Linear(before, after), *([nn.ReLU()] if i < len(sizes) - 2 else [])]
    return nn.Sequential(*layers)


def to_network(module: nn.Sequential, about: dict) -> Network:
    layers = [
        (layer.weight.detach().numpy().copy(), layer.bias.detach().numpy().copy())
        for layer in module
        if isinstance(layer, nn.Linear)
    ]
    size = SIZES[0]
    return Network(layers, np.zeros(size, np.float32), np.ones(size, np.float32), about)


def fit(module: nn.Sequential, rows: torch.Tensor, epochs: int, seed: int) -> None:
    order = torch.Generator().manual_seed(seed)
    optimizer = torch.optim.AdamW(module.parameters(), lr=2e-3, weight_decay=1e-5)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, epochs)
    for _ in range(epochs):
        for part in torch.randperm(len(rows), generator=order).split(256):
            optimizer.zero_grad()
            nn.functional.mse_loss(module(rows[part]), rows[part]).backward()
            optimizer.step()
        schedule.step()


def train(count: int = 20_000, epochs: int = 40, seed: int = 7) -> tuple[Network, dict]:
    torch.manual_seed(seed)
    module = as_module(SIZES)
    fit(module, torch.from_numpy(ordinary_windows(count, seed)), epochs, seed)
    about = {"version": VERSION, "features": list(FEATURES), "border": 1.0,
             "framework": f"PyTorch {torch.__version__.split('+')[0]}"}  # fmt: skip
    plain = AnomalyModel(to_network(module, about))
    # Services that the training never saw set the border.
    errors = plain.errors(ordinary_windows(count // 2, seed + 1)).sum(axis=1)
    about["border"] = float(np.quantile(errors, 1 - FALSE_ALARMS))
    model = AnomalyModel(to_network(module, about))
    ordinary = model.errors(ordinary_windows(count // 2, seed + 2)).sum(axis=1)
    found = {
        kind: round(float(np.mean([v.unusual for v in model.judge(troubled_windows(kind, count // 20, seed + 3))])), 4)
        for kind in TROUBLE
    }
    results = {
        "version": VERSION,
        "framework": about["framework"],
        "trainedOn": count,
        "testedOn": count // 2,
        "falseAlarms": round(float(np.mean(ordinary >= about["border"])), 5),
        "found": found,
    }
    return model.network, results


def problems(results: dict) -> list[str]:
    said = [f"finds only {share:.0%} of: {kind}" for kind, share in results["found"].items() if share < NEEDED["found"]]
    if results["falseAlarms"] > NEEDED["falseAlarms"]:
        said.append(f"calls {results['falseAlarms']:.1%} of the ordinary windows unusual")
    return said


def main(folder: Path = FILES, **sizes: int) -> None:
    network, results = train(**sizes)
    if said := problems(results):
        sys.exit(f"This version is not good enough: it {'; it '.join(said)}")
    folder.mkdir(exist_ok=True)
    (folder / "anomaly.npz").write_bytes(network.to_bytes())
    (folder / "anomaly.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

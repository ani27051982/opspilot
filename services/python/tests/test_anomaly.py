# Author: Animesh Kumar Dubey
import json
import runpy

import numpy as np
import pytest
import torch

from app.anomaly import FEATURES, STEPS, AnomalyModel, report
from app.network import Network
from app.synthetic import TROUBLE, ordinary_windows, troubled_windows
from app.training import anomaly as training

SMALL = {"count": 2000, "epochs": 6}


@pytest.fixture(scope="module")
def shipped():
    return AnomalyModel.load()


def test_the_shipped_model_keeps_its_promise_on_new_windows(shipped):
    ordinary = shipped.judge(ordinary_windows(2000, seed=99))
    assert np.mean([verdict.unusual for verdict in ordinary]) < 0.01
    for kind in TROUBLE:
        found = [verdict.unusual for verdict in shipped.judge(troubled_windows(kind, 200, seed=98))]
        assert np.mean(found) >= 0.95, kind


def test_it_says_what_is_unusual(shipped):
    for kind, reason in {"memory leak": "memory", "growing backlog": "waiting messages",
                         "no connections left": "database connections"}.items():  # fmt: skip
        verdicts = shipped.judge(troubled_windows(kind, 50, seed=5))
        assert np.mean([reason in verdict.reasons for verdict in verdicts]) > 0.8, kind


def test_the_report_belongs_to_the_model(shipped):
    assert report()["version"] == shipped.network.about["version"] == 1
    assert shipped.network.about["features"] == list(FEATURES)


def test_numpy_and_pytorch_agree():
    torch.manual_seed(1)
    module = training.as_module(training.SIZES)
    windows = ordinary_windows(5, 1)
    network = Network.from_bytes(training.to_network(module, {"a": 1}).to_bytes())
    np.testing.assert_allclose(network(windows), module(torch.from_numpy(windows)).detach().numpy(), atol=1e-4)
    assert windows.shape == (5, STEPS * len(FEATURES)) and network.about == {"a": 1}


def test_a_training_writes_the_model_and_its_report(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(training.NEEDED, "found", 0.5)
    monkeypatch.setitem(training.NEEDED, "falseAlarms", 0.05)
    training.main(tmp_path / "models", **SMALL)
    written = json.loads((tmp_path / "models" / "anomaly.json").read_text())
    assert written == json.loads(capsys.readouterr().out)
    assert set(written["found"]) == set(TROUBLE)
    assert AnomalyModel.load(tmp_path / "models").label == "anomaly:1"


def test_a_bad_version_is_not_written(tmp_path, monkeypatch):
    results = {"found": {"memory leak": 0.4, "no traffic": 1.0}, "falseAlarms": 0.2}
    monkeypatch.setattr(training, "train", lambda **_: (None, results))
    with pytest.raises(SystemExit, match="finds only 40% of: memory leak; it calls 20.0% of the ordinary windows"):
        training.main(tmp_path / "models")
    assert not (tmp_path / "models").exists()


def test_it_runs_as_a_command(monkeypatch):
    monkeypatch.setattr(torch, "manual_seed", lambda _: (_ for _ in ()).throw(InterruptedError))
    with pytest.raises(InterruptedError):
        runpy.run_path(training.__file__, run_name="__main__")

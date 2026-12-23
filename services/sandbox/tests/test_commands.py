# Author: Animesh Kumar Dubey
from datetime import UTC, datetime, timedelta

import pytest

from app.actions import Action, EstateTarget
from app.commands import Commands
from app.estate import Estate

SOON = datetime.now(UTC) + timedelta(hours=1)
SCALE = Action("SCALE", "web-edge", {"replicas": 9})


@pytest.fixture
def estate():
    return Estate()


@pytest.fixture
def commands(tmp_path, estate):
    return Commands(tmp_path / "commands.db", EstateTarget(estate))


def test_a_command_runs_once(commands, estate):
    first = commands.run("c-1", SCALE, SOON)
    assert (first["status"], first["before"]["replicas"], first["after"]["replicas"]) == ("DONE", 6, 9)
    estate.services["web-edge"].replicas = 7
    assert commands.run("c-1", SCALE, SOON) == first
    assert estate.services["web-edge"].replicas == 7


def test_an_undo_puts_it_back_once(commands, estate, tmp_path):
    commands.run("c-1", SCALE, SOON)
    again = Commands(tmp_path / "commands.db", EstateTarget(estate))  # as after a restart
    assert again.undo("c-1")["status"] == "UNDONE"
    assert estate.services["web-edge"].replicas == 6
    estate.services["web-edge"].replicas = 7
    assert again.undo("c-1")["status"] == "UNDONE"
    assert estate.services["web-edge"].replicas == 7


def test_an_undo_that_comes_first_stops_the_command(commands, estate):
    assert commands.undo("c-1")["status"] == "VOID"
    assert commands.run("c-1", SCALE, SOON)["status"] == "VOID"
    assert estate.services["web-edge"].replicas == 6


def test_late_and_unknown_commands_are_refused(commands):
    late = commands.run("c-1", SCALE, datetime.now(UTC) - timedelta(seconds=1))
    assert (late["status"], late["detail"]) == ("REFUSED", "The command came after its time was over")
    strange = commands.run("c-2", Action("RESTART", "billing", {}), SOON)
    assert strange["status"] == "REFUSED"
    assert commands.undo("c-2")["status"] == "REFUSED"


def test_a_command_that_was_cut_off_can_be_taken_back(commands, estate, monkeypatch):
    whole = commands.target.apply

    def cut_off(action):
        whole(action)
        raise ConnectionError("the cluster went away")

    monkeypatch.setattr(commands.target, "apply", cut_off)
    with pytest.raises(ConnectionError):
        commands.run("c-1", SCALE, SOON)
    assert commands.get("c-1")["status"] == "RUNNING"
    assert estate.services["web-edge"].replicas == 9
    assert commands.undo("c-1")["status"] == "UNDONE"
    assert estate.services["web-edge"].replicas == 6

# Author: Animesh Kumar Dubey
"""The report on both engines. Databricks is played by DuckDB, which gets the very statements of
Databricks after sqlglot translated them, so their grammar and their meaning are tested without an account."""

import re
from datetime import date, datetime

import duckdb
import httpx
import pytest
import sqlglot

from app import lakehouse
from app.lakehouse import Databricks, DeltaFolder, open_lakehouse, reliability
from tests.conftest import event


def closed(number, service, minutes, cause="BAD_DEPLOY", severity="SEV2", at="2026-12-09T12:00:00Z", tenant="n"):
    data = {"service": service, "severity": severity, "rootCause": cause, "minutesOpen": minutes, "alerts": 3,
            "outcome": "FIXED"}  # fmt: skip
    return event("incident.closed", data, number, tenant, at)


def finished(number, action, status, by_agents=True):
    data = {"service": "shop", "action": action, "status": status, "proposedByAgents": by_agents}
    return event("change.finished", data, number, "n")


EVENTS = [
    closed(1, "shop", 10, severity="SEV1"), closed(2, "shop", 30), closed(3, "shop", 20, at="2026-12-16T12:00:00Z"),
    closed(4, "users", 5, cause=None), closed(5, "shop", 99, tenant="somebody-else"),
    closed(6, "shop", 99, at="2027-01-01T00:00:00Z"),
    finished(1, "ROLLBACK", "VERIFIED"), finished(2, "ROLLBACK", "UNDONE", False), finished(3, "SCALE", "VERIFIED"),
]  # fmt: skip


class DuckBricks:
    """Speaks like the Databricks connector."""

    def __init__(self, asked):
        self.db, self.asked = duckdb.connect(), asked
        self.db.execute("SET TimeZone = 'UTC'; CREATE SCHEMA history")

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def execute(self, statement, values=None):
        self.asked.append(statement)
        if "broken" in self.asked:
            self.asked.remove("broken")
            raise ConnectionError("the warehouse went to sleep")
        plain = re.sub(r"USING DELTA CLUSTER BY \(.*\)", "", statement.replace("opspilot.history", "history"))
        # DuckDB takes values for a table in brackets only.
        plain = re.sub(r"SELECT \* FROM VALUES (.*) AS v\((.*?)\)", r"SELECT * FROM (VALUES \1) AS v(\2)", plain)
        done = self.db.execute(sqlglot.transpile(plain, read="databricks", write="duckdb")[0], values or {})
        self.description = done.description if plain.lstrip().startswith("SELECT") else None
        self.rows = done.fetchall() if self.description else []

    def fetchall(self):
        return self.rows


@pytest.fixture
def databricks(monkeypatch):
    asked, connections = [], []

    def connect(server_hostname, http_path, credentials_provider):
        assert (server_hostname, http_path) == ("dbc.example", "/sql/1")
        assert credentials_provider()() == {"Authorization": "Bearer t"}
        connections.append(1)
        warehouse.db.asked = asked
        return warehouse.db

    monkeypatch.setattr(lakehouse.databricks_sql, "connect", connect)
    env = {"DATABRICKS_HOST": "dbc.example", "DATABRICKS_HTTP_PATH": "/sql/1", "DATABRICKS_CLIENT_ID": "c",
           "DATABRICKS_CLIENT_SECRET": "s"}  # fmt: skip
    forms = []

    def token(request):
        forms.append(request.content.decode())
        return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})

    warehouse = Databricks(env, httpx.Client(transport=httpx.MockTransport(token)))
    warehouse.db, warehouse.asked, warehouse.connections, warehouse.forms = DuckBricks(asked), asked, connections, forms
    return warehouse


@pytest.fixture
def folder(tmp_path):
    return DeltaFolder(str(tmp_path / "lake"))


@pytest.mark.parametrize("engine", ["databricks", "folder"])
def test_the_report_is_the_same_on_both_engines(engine, request, monkeypatch):
    monkeypatch.setattr(lakehouse, "BATCH", 4)
    store = request.getfixturevalue(engine)
    store.load(EVENTS[:6])
    store.load(EVENTS)  # Kafka may bring events twice
    report = reliability(store, "n", date(2026, 12, 1), date(2026, 12, 31))
    assert report["services"] == [
        {"service": "shop", "incidents": 3, "sev1": 1, "alerts": 9, "medianMinutes": 20.0, "longestMinutes": 30.0},
        {"service": "users", "incidents": 1, "sev1": 0, "alerts": 3, "medianMinutes": 5.0, "longestMinutes": 5.0},
    ]
    assert report["causes"] == [
        {"cause": "BAD_DEPLOY", "incidents": 3, "medianMinutes": 20.0},
        {"cause": "UNKNOWN", "incidents": 1, "medianMinutes": 5.0},
    ]
    assert report["changes"] == [
        {"action": "ROLLBACK", "total": 2, "worked": 1, "undone": 1, "proposedByAgents": 1},
        {"action": "SCALE", "total": 1, "worked": 1, "undone": 0, "proposedByAgents": 1},
    ]
    weeks = [
        (w["week"].date() if isinstance(w["week"], datetime) else w["week"], w["incidents"]) for w in report["weeks"]
    ]
    assert weeks == [(date(2026, 12, 7), 3), (date(2026, 12, 14), 1)]


def test_databricks_gets_a_token_and_a_new_connection_after_an_error(databricks):
    databricks.load(EVENTS[:1])
    assert "scope=all-apis" in databricks.forms[0]
    databricks.asked.append("broken")
    with pytest.raises(ConnectionError):
        databricks.load(EVENTS[:1])
    databricks.db.execute = DuckBricks.execute.__get__(databricks.db)
    databricks.db.db.execute("DROP TABLE history.events")
    databricks.load(EVENTS[1:2])
    assert len(databricks.connections) == 2


def test_many_small_loads_are_put_together(folder):
    for number in range(101):
        folder.load([closed(number, "shop", 1)])
    assert reliability(folder, "n", date(2026, 12, 1), date(2026, 12, 31))["services"][0]["incidents"] == 101


def test_the_setting_chooses_the_engine(tmp_path):
    assert isinstance(open_lakehouse({"LAKEHOUSE_URL": str(tmp_path)}), DeltaFolder)
    env = {"DATABRICKS_HOST": "h", "DATABRICKS_HTTP_PATH": "p", "DATABRICKS_CLIENT_ID": "c",
           "DATABRICKS_CLIENT_SECRET": "s"}  # fmt: skip
    assert isinstance(open_lakehouse(env), Databricks)

# Author: Animesh Kumar Dubey
"""The long history: every incident, investigation and change, in Delta tables on Databricks.

The questions are written once, in the SQL of Databricks. With DATABRICKS_HOST they run on a Databricks
SQL warehouse. Without it the same Delta table lies in a folder or a bucket, and DuckDB answers after
sqlglot translated the question, so a laptop and the tests need no account.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, Protocol

import duckdb
import httpx
import pyarrow as pa
import sqlglot
from databricks import sql as databricks_sql
from deltalake import DeltaTable, write_deltalake

from app.security import ServiceToken

COLUMNS = ("event_id", "type", "tenant", "at", "data")
SCHEMA = pa.schema([(name, pa.timestamp("us", "UTC") if name == "at" else pa.string()) for name in COLUMNS])
BATCH = 40  # Databricks takes 256 values in one statement

# One line per event, turned into columns. {events} is the table.
CLOSED = """
SELECT tenant, at AS closed_at, get_json_object(data, '$.service') AS service,
    get_json_object(data, '$.severity') AS severity, get_json_object(data, '$.rootCause') AS cause,
    get_json_object(data, '$.outcome') AS outcome,
    CAST(get_json_object(data, '$.minutesOpen') AS DOUBLE) AS minutes_open,
    CAST(get_json_object(data, '$.alerts') AS INT) AS alerts
FROM {events} WHERE type = 'incident.closed'
"""
FINISHED = """
SELECT tenant, at AS finished_at, get_json_object(data, '$.service') AS service,
    get_json_object(data, '$.action') AS action, get_json_object(data, '$.status') AS status,
    CAST(get_json_object(data, '$.proposedByAgents') AS BOOLEAN) AS by_agents
FROM {events} WHERE type = 'change.finished'
"""
QUESTIONS = {
    "services": f"""
        SELECT service, count(*) AS incidents, sum(CASE WHEN severity = 'SEV1' THEN 1 ELSE 0 END) AS sev1,
            sum(alerts) AS alerts, median(minutes_open) AS medianMinutes, max(minutes_open) AS longestMinutes
        FROM ({CLOSED}) WHERE tenant = :tenant AND closed_at >= :since AND closed_at < :until
        GROUP BY service ORDER BY incidents DESC, service""",
    "causes": f"""
        SELECT coalesce(cause, 'UNKNOWN') AS cause, count(*) AS incidents, median(minutes_open) AS medianMinutes
        FROM ({CLOSED}) WHERE tenant = :tenant AND closed_at >= :since AND closed_at < :until
        GROUP BY coalesce(cause, 'UNKNOWN') ORDER BY incidents DESC, cause""",
    "changes": f"""
        SELECT action, count(*) AS total, sum(CASE WHEN status = 'VERIFIED' THEN 1 ELSE 0 END) AS worked,
            sum(CASE WHEN status = 'UNDONE' THEN 1 ELSE 0 END) AS undone,
            sum(CASE WHEN by_agents THEN 1 ELSE 0 END) AS proposedByAgents
        FROM ({FINISHED}) WHERE tenant = :tenant AND finished_at >= :since AND finished_at < :until
        GROUP BY action ORDER BY total DESC, action""",
    "weeks": f"""
        SELECT date_trunc('WEEK', closed_at) AS week, count(*) AS incidents, median(minutes_open) AS medianMinutes
        FROM ({CLOSED}) WHERE tenant = :tenant AND closed_at >= :since AND closed_at < :until
        GROUP BY date_trunc('WEEK', closed_at) ORDER BY week""",
}


class Lakehouse(Protocol):
    def load(self, events: list[dict[str, Any]]) -> None: ...
    def ask(self, question: str, values: Mapping[str, Any]) -> list[dict[str, Any]]: ...


def _rows(events: list[dict[str, Any]]) -> list[tuple]:
    """A repeated event has the same id and counts once."""
    known = {event["eventId"]: event for event in events}
    return [
        (e["eventId"], e["type"], e["tenant"], datetime.fromisoformat(e["at"]), json.dumps(e["data"]))
        for e in known.values()
    ]


class DeltaFolder:
    def __init__(self, url: str) -> None:
        self.url = url
        self.lock = threading.Lock()

    def load(self, events: list[dict[str, Any]]) -> None:
        columns = zip(*_rows(events), strict=True)
        new = pa.table([pa.array(column, field.type) for column, field in zip(columns, SCHEMA, strict=True)], SCHEMA)
        with self.lock:
            if not DeltaTable.is_deltatable(self.url):
                write_deltalake(self.url, new)
                return
            table = DeltaTable(self.url)
            merge = table.merge(new, "old.event_id = new.event_id", source_alias="new", target_alias="old")
            merge.when_not_matched_insert_all().execute()
            if table.version() % 100 == 0:  # many small files make every question slow
                table.optimize.compact()

    def ask(self, question: str, values: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not DeltaTable.is_deltatable(self.url):
            return []
        events = DeltaTable(self.url).to_pyarrow_table()  # noqa: F841, DuckDB finds it by its name
        translated = sqlglot.transpile(question.format(events="events"), read="databricks", write="duckdb")[0]
        with duckdb.connect() as db:
            db.execute("SET TimeZone = 'UTC'")
            db.register("events", events)
            answer = db.execute(translated, dict(values))
            names = [column[0] for column in answer.description]
            return [dict(zip(names, row, strict=True)) for row in answer.fetchall()]


class Databricks:
    """One connection, used by one thread at a time, and opened again after an error."""

    def __init__(self, env: Mapping[str, str], http: httpx.Client | None = None) -> None:
        self.host, self.path = env["DATABRICKS_HOST"], env["DATABRICKS_HTTP_PATH"]
        self.table = env.get("DATABRICKS_TABLE", "opspilot.history.events")
        self.token = ServiceToken(f"https://{self.host}/oidc/v1/token", env["DATABRICKS_CLIENT_ID"],
                                  env["DATABRICKS_CLIENT_SECRET"], http, scope="all-apis")  # fmt: skip
        self.lock = threading.Lock()
        self.connection: Any = None

    def _connect(self) -> Any:
        connection = databricks_sql.connect(
            server_hostname=self.host, http_path=self.path,
            credentials_provider=lambda: lambda: {"Authorization": f"Bearer {self.token()}"},
        )  # fmt: skip
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE TABLE IF NOT EXISTS {self.table} (event_id STRING NOT NULL, type STRING NOT NULL, "
                           "tenant STRING NOT NULL, at TIMESTAMP NOT NULL, data STRING) USING DELTA "
                           "CLUSTER BY (tenant, at)")  # fmt: skip
        return connection

    def _run(self, statement: str, values: Mapping[str, Any]) -> list[dict[str, Any]]:
        with self.lock:
            try:
                self.connection = self.connection or self._connect()
                with self.connection.cursor() as cursor:
                    cursor.execute(statement, dict(values))
                    names = [column[0] for column in cursor.description or []]
                    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()] if names else []
            except Exception:
                self.connection = None  # the next call opens a new one
                raise

    def load(self, events: list[dict[str, Any]]) -> None:
        rows = _rows(events)
        for start in range(0, len(rows), BATCH):
            part = rows[start : start + BATCH]
            values = {
                f"{name}_{i}": value for i, row in enumerate(part) for name, value in zip(COLUMNS, row, strict=True)
            }
            lines = ", ".join("(" + ", ".join(f":{name}_{i}" for name in COLUMNS) + ")" for i in range(len(part)))
            self._run(f"MERGE INTO {self.table} AS old USING (SELECT * FROM VALUES {lines} AS v({', '.join(COLUMNS)})) "
                      "AS new ON old.event_id = new.event_id WHEN NOT MATCHED THEN INSERT *", values)  # fmt: skip

    def ask(self, question: str, values: Mapping[str, Any]) -> list[dict[str, Any]]:
        return self._run(question.format(events=self.table), values)


def open_lakehouse(env: Mapping[str, str]) -> Lakehouse:
    return Databricks(env) if env.get("DATABRICKS_HOST") else DeltaFolder(env.get("LAKEHOUSE_URL", "/data/lakehouse"))


def reliability(lakehouse: Lakehouse, tenant: str, first: date, last: date) -> dict[str, Any]:
    """The report on a range of days, both included."""
    values = {"tenant": tenant, "since": first.isoformat(), "until": (last + timedelta(days=1)).isoformat()}
    return {"from": first, "to": last} | {
        name: _named(name, lakehouse.ask(question, values)) for name, question in QUESTIONS.items()
    }


def _named(question: str, rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Databricks answers with column names in small letters."""
    wanted = {name.lower(): name for name in ("medianMinutes", "longestMinutes", "proposedByAgents")}
    return [{wanted.get(key.lower(), key): value for key, value in row.items()} for row in rows]

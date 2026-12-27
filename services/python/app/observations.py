# Author: Animesh Kumar Dubey
"""What the services sent: metrics, log lines, traces and changes, kept in ClickHouse.

Everything is asked for one company at a time. The tools of the agents use a ClickHouse user that may
only read (infra/clickhouse/reader.xml), so nothing an agent does can change what was observed.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import clickhouse_connect

SIGNALS = ("request_rate", "error_rate", "latency_p95_ms", "cpu", "memory", "pool_usage", "queue_lag", "restarts",
           "replicas")  # fmt: skip
TABLES = (
    """CREATE TABLE IF NOT EXISTS metric (tenant LowCardinality(String), service LowCardinality(String),
    name LowCardinality(String), at DateTime64(3, 'UTC'), value Float64)
    ENGINE = MergeTree PARTITION BY toDate(at) ORDER BY (tenant, service, name, at)
    TTL toDateTime(at) + INTERVAL 30 DAY""",
    """CREATE TABLE IF NOT EXISTS log (tenant LowCardinality(String), service LowCardinality(String),
    version LowCardinality(String), at DateTime64(3, 'UTC'), level LowCardinality(String), body String)
    ENGINE = MergeTree PARTITION BY toDate(at) ORDER BY (tenant, service, at) TTL toDateTime(at) + INTERVAL 14 DAY""",
    """CREATE TABLE IF NOT EXISTS span (tenant LowCardinality(String), trace_id String, span_id String,
    parent_id String, service LowCardinality(String), at DateTime64(3, 'UTC'), duration_ms Float64, failed Bool)
    ENGINE = MergeTree PARTITION BY toDate(at) ORDER BY (tenant, service, at) TTL toDateTime(at) + INTERVAL 7 DAY""",
    """CREATE TABLE IF NOT EXISTS change (id String, tenant LowCardinality(String), service LowCardinality(String),
    kind LowCardinality(String), at DateTime64(3, 'UTC'), version String, previous_version String, summary String,
    by String) ENGINE = ReplacingMergeTree ORDER BY (tenant, service, at, id)""",
)
COLUMNS = {
    "metric": ["tenant", "service", "name", "at", "value"],
    "log": ["tenant", "service", "version", "at", "level", "body"],
    "span": ["tenant", "trace_id", "span_id", "parent_id", "service", "at", "duration_ms", "failed"],
    "change": ["id", "tenant", "service", "kind", "at", "version", "previous_version", "summary", "by"],
}


class Observations:
    """One client for each thread, because a ClickHouse session answers one question at a time."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.local = threading.local()

    @property
    def db(self) -> Any:
        if not hasattr(self.local, "db"):
            self.local.db = clickhouse_connect.get_client(
                dsn=self.url, connect_timeout=3, send_receive_timeout=10, autogenerate_session_id=False
            )
        return self.local.db

    def prepare(self) -> None:
        for table in TABLES:
            self.db.command(table)

    def add(self, table: str, rows: Sequence[Sequence[Any]]) -> None:
        if rows:
            self.db.insert(table, rows, column_names=COLUMNS[table])

    def _ask(self, question: str, **values: Any) -> list[dict[str, Any]]:
        answer = self.db.query(question, parameters=values)
        return [dict(row) for row in answer.named_results()]

    def services(self, since: datetime) -> list[tuple[str, str]]:
        found = self._ask(
            "SELECT DISTINCT tenant, service FROM metric WHERE at > {since:DateTime64} ORDER BY tenant, service",
            since=since,
        )
        return [(row["tenant"], row["service"]) for row in found]

    def series(
        self, tenant: str, service: str, names: Iterable[str], since: datetime, until: datetime, step: int
    ) -> dict[str, list[tuple[datetime, float]]]:
        """The mean of each signal for every ``step`` seconds."""
        rows = self._ask(
            "SELECT name, toStartOfInterval(at, toIntervalSecond({step:UInt32})) AS moment, avg(value) AS mean "
            "FROM metric WHERE tenant = {tenant:String} AND service = {service:String} "
            "AND name IN {names:Array(String)} AND at >= {since:DateTime64} AND at < {until:DateTime64} "
            "GROUP BY name, moment ORDER BY name, moment",
            tenant=tenant, service=service, names=list(names), since=since, until=until, step=step,
        )  # fmt: skip
        found: dict[str, list[tuple[datetime, float]]] = {name: [] for name in names}
        for row in rows:
            found[row["name"]].append((row["moment"].replace(tzinfo=UTC), row["mean"]))
        return found

    def summary(self, tenant: str, service: str, at: datetime) -> list[dict[str, Any]]:
        """Each signal as its last four readings show it, next to its usual value in the two hours before."""
        rows = self._ask(
            "SELECT name, arrayAvg(reading -> reading.2, arraySlice(arrayReverseSort(reading -> reading.1, "
            "groupArrayIf((at, value), at > {recent:DateTime64})), 1, 4)) AS now, "
            "quantileIf(0.5)(value, at <= {before:DateTime64}) AS usual, "
            "countIf(at <= {before:DateTime64}) AS known, max(value) AS most FROM metric "
            "WHERE tenant = {tenant:String} AND service = {service:String} AND at > {since:DateTime64} "
            "AND at <= {at:DateTime64} GROUP BY name HAVING countIf(at > {recent:DateTime64}) > 0 ORDER BY name",
            tenant=tenant, service=service, at=at, recent=at - timedelta(minutes=3),
            before=at - timedelta(minutes=10), since=at - timedelta(hours=2),
        )  # fmt: skip
        return [
            {"name": r["name"], "now": r["now"], "usual": r["usual"] if r["known"] else None, "most": r["most"]}
            for r in rows
        ]

    def complaints(self, tenant: str, service: str, since: datetime, limit: int = 5) -> list[dict[str, Any]]:
        """Warnings and errors, with numbers left out so that the same complaint counts as one."""
        return self._ask(
            "SELECT any(body) AS line, level, count() AS times, min(at) AS first, max(at) AS last FROM log "
            "WHERE tenant = {tenant:String} AND service = {service:String} AND at > {since:DateTime64} "
            "AND level IN ('WARN', 'ERROR') GROUP BY replaceRegexpAll(body, '[0-9]+', '#') AS shape, level "
            "ORDER BY level = 'ERROR' DESC, times DESC LIMIT {limit:UInt32}",
            tenant=tenant, service=service, since=since, limit=limit,
        )  # fmt: skip

    def search(self, tenant: str, service: str | None, text: str, since: datetime, limit: int) -> list[dict[str, Any]]:
        return self._ask(
            "SELECT service, at, level, body FROM log WHERE tenant = {tenant:String} "
            "AND ({service:String} = '' OR service = {service:String}) AND at > {since:DateTime64} "
            "AND positionCaseInsensitive(body, {text:String}) > 0 ORDER BY at DESC LIMIT {limit:UInt32}",
            tenant=tenant, service=service or "", text=text, since=since, limit=limit,
        )  # fmt: skip

    def calls(self, tenant: str, service: str, since: datetime) -> list[dict[str, Any]]:
        """How the calls from this service to others went."""
        return self._ask(
            "SELECT called.service AS service, count() AS calls, avg(called.failed) AS failing, "
            "quantile(0.95)(called.duration_ms) AS p95 FROM span AS called INNER JOIN "
            "(SELECT trace_id, span_id FROM span WHERE tenant = {tenant:String} AND service = {service:String} "
            "AND at > {since:DateTime64}) AS own ON called.trace_id = own.trace_id AND called.parent_id = own.span_id "
            "WHERE called.tenant = {tenant:String} AND called.at > {since:DateTime64} "
            "GROUP BY service ORDER BY failing DESC",
            tenant=tenant, service=service, since=since,
        )  # fmt: skip

    def changes(self, tenant: str, services: Sequence[str], since: datetime, limit: int = 20) -> list[dict[str, Any]]:
        return self._ask(
            "SELECT service, kind, at, version, previous_version, summary, by FROM change FINAL "
            "WHERE tenant = {tenant:String} AND at > {since:DateTime64} "
            "AND (empty({services:Array(String)}) OR service IN {services:Array(String)}) "
            "ORDER BY at DESC LIMIT {limit:UInt32}",
            tenant=tenant, services=list(services), since=since, limit=limit,
        )  # fmt: skip


_NAMES = r"(?:password|passwd|secret|token|api[_-]?key|authorization)"
# Also as a part of a name (DB_PASSWORD, accessToken) and as JSON. The lengths keep long lines quick.
_SECRETS = re.compile(
    rf"(?i)((?<![\w-])[\w-]{{0,60}}{_NAMES}(?:[_-][\w-]{{0,60}})?[\"']?\s*[=:]\s*|\b{_NAMES}\b\s+)"
    r"(?:(?:bearer|basic)\s+)?(?:\"(?:[^\"\\]|\\.)*\"|'[^']*'|\S+)"
)


def without_secrets(line: str) -> str:
    """Log lines go to people and to a language model, and some services write down what they should not."""
    return _SECRETS.sub(r"\1[removed]", line)

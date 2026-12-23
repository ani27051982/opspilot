# Author: Animesh Kumar Dubey
"""Turns what the OpenTelemetry Collector put on Kafka (OTLP as JSON) into rows for ClickHouse."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from app.observations import SIGNALS, Observations, without_secrets

TENANT = "opspilot.tenant"


def _moment(nanos: str | int) -> datetime:
    return datetime.fromtimestamp(int(nanos) / 1e9, UTC)


def _about(entry: dict[str, Any]) -> tuple[str, str, str]:
    found = {a["key"]: a["value"].get("stringValue", "") for a in entry["resource"]["attributes"]}
    return found[TENANT], found["service.name"], found.get("service.version", "")


def metrics(message: dict[str, Any]) -> Iterator[list[Any]]:
    for entry in message["resourceMetrics"]:
        tenant, service, _ = _about(entry)
        for scope in entry["scopeMetrics"]:
            for metric in scope["metrics"]:
                if metric["name"] in SIGNALS:
                    for point in metric["gauge"]["dataPoints"]:
                        value = point.get("asDouble", point.get("asInt", 0))
                        yield [tenant, service, metric["name"], _moment(point["timeUnixNano"]), float(value)]


def logs(message: dict[str, Any]) -> Iterator[list[Any]]:
    for entry in message["resourceLogs"]:
        tenant, service, version = _about(entry)
        for scope in entry["scopeLogs"]:
            for line in scope["logRecords"]:
                body = without_secrets(line["body"]["stringValue"])[:2000]
                yield [tenant, service, version, _moment(line["timeUnixNano"]), line.get("severityText", "INFO"), body]


def spans(message: dict[str, Any]) -> Iterator[list[Any]]:
    for entry in message["resourceSpans"]:
        tenant, service, _ = _about(entry)
        for scope in entry["scopeSpans"]:
            for span in scope["spans"]:
                began, ended = int(span["startTimeUnixNano"]), int(span["endTimeUnixNano"])
                failed = span.get("status", {}).get("code") in (2, "STATUS_CODE_ERROR")
                yield [tenant, span["traceId"], span["spanId"], span.get("parentSpanId", ""), service, _moment(began),
                       (ended - began) / 1e6, failed]  # fmt: skip


KINDS = {"resourceMetrics": ("metric", metrics), "resourceLogs": ("log", logs), "resourceSpans": ("span", spans)}


class Ingest:
    def __init__(self, store: Observations) -> None:
        self.store = store

    def __call__(self, messages: list[dict[str, Any]]) -> None:
        rows: dict[str, list[list[Any]]] = {}
        for message in messages:
            kind = next((kind for kind in KINDS if kind in message), None)
            if kind is None:
                raise ValueError("This is not telemetry")
            table, read = KINDS[kind]
            rows.setdefault(table, []).extend(read(message))
        for table, content in rows.items():
            self.store.add(table, content)


def change_row(event: dict[str, Any]) -> list[Any]:
    data = event["data"]
    return [event["eventId"], event["tenant"], data["service"], data["kind"], datetime.fromisoformat(data["at"]),
            data.get("version") or "", data.get("previousVersion") or "", data["summary"], data["by"]]  # fmt: skip

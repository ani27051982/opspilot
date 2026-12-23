# Author: Animesh Kumar Dubey
"""What the services of the estate would send themselves: metrics, log lines and traces over OTLP."""

from __future__ import annotations

import random
import secrets
from dataclasses import asdict

import httpx

from app.estate import POOL, Estate, Service, Signals

SEVERITY = {"INFO": 9, "WARN": 13, "ERROR": 17}


def _text(key: str, value: str) -> dict:
    return {"key": key, "value": {"stringValue": value}}


class Emitter:
    def __init__(self, url: str, tenant: str, http: httpx.Client, seed: int = 11) -> None:
        self.url, self.tenant, self.http = url.rstrip("/"), tenant, http
        self.random = random.Random(seed)

    def _resource(self, service: Service) -> dict:
        about = {"service.name": service.name, "service.version": service.version, "opspilot.tenant": self.tenant}
        return {"attributes": [_text(key, value) for key, value in about.items()]}

    def _noisy(self, name: str, value: float) -> float:
        if name in ("queue_lag", "restarts", "replicas", "memory") or value >= 1 and name in ("cpu", "pool_usage"):
            return value
        return max(value * self.random.gauss(1.0, 0.05), 0.0)

    def send(self, estate: Estate, at: float) -> None:
        nanos = str(int(at * 1e9))
        seen = {name: estate.signals(name) for name in estate.services}
        metrics, logs = [], []
        for name, service in estate.services.items():
            values = {key: self._noisy(key, value) for key, value in asdict(seen[name]).items()}
            points = [
                {"name": key, "gauge": {"dataPoints": [{"timeUnixNano": nanos, "asDouble": value}]}}
                for key, value in values.items()
            ]
            resource = self._resource(service)
            metrics.append({"resource": resource, "scopeMetrics": [{"metrics": points}]})
            lines = [
                {"timeUnixNano": nanos, "severityNumber": SEVERITY[level], "severityText": level,
                 "body": {"stringValue": text}}
                for level, text in self.lines(estate, service, seen[name])
            ]  # fmt: skip
            logs.append({"resource": resource, "scopeLogs": [{"logRecords": lines}]})
        self._post("metrics", {"resourceMetrics": metrics})
        self._post("logs", {"resourceLogs": logs})
        self._post("traces", {"resourceSpans": self.trace(estate, seen, at)})

    def _post(self, kind: str, body: dict) -> None:
        self.http.post(f"{self.url}/v1/{kind}", json=body).raise_for_status()

    def lines(self, estate: Estate, service: Service, signals: Signals) -> list[tuple[str, str]]:
        """An ordinary line, and what the service would complain about."""
        rate = f"{signals.request_rate:.0f}"
        found = [("INFO", f"served {rate} requests per second, p95 {signals.latency_p95_ms:.0f} ms")]
        defect = estate.defects.get((service.name, service.version))
        if defect:
            found.append(("ERROR" if defect.errors else "WARN", defect.line))
        if signals.pool_usage >= 1:
            found.append(("ERROR", f"Connection is not available, request timed out after 3000 ms "
                                   f"(pool size {service.config[POOL]}, all in use)"))  # fmt: skip
        if signals.memory > 0.75:
            found.append(("WARN", f"GC overhead: {signals.memory:.0%} of the memory is in use after a full collection"))
        if service.up_for < 15:
            found.append(("INFO", f"started version {service.version}"))
        if signals.cpu > 0.85:
            found.append(("WARN", f"request queue is growing, processor at {signals.cpu:.0%}"))
        if signals.queue_lag > 5000:
            found.append(("WARN", f"consumer group is {signals.queue_lag:.0f} messages behind"))
        if service.outage:
            found.append(("ERROR", "could not accept connection: the storage does not answer"))
        for called in service.depends_on:
            if not estate.healthy(called) and estate.signals(called).error_rate > 0.03:
                found.append(("ERROR", f"call to {called} failed: upstream timeout"))
        return found

    def trace(self, estate: Estate, seen: dict[str, Signals], at: float) -> list[dict]:
        """One request from the edge through everything it calls."""
        trace_id, spans = secrets.token_hex(16), []

        def visit(name: str, parent: str, start: float) -> None:
            service, now = estate.services[name], seen[name]
            span_id = secrets.token_hex(8)
            span = {
                "traceId": trace_id,
                "spanId": span_id,
                "parentSpanId": parent,
                "name": f"{name} handle",
                "startTimeUnixNano": str(int(start * 1e9)),
                "endTimeUnixNano": str(int((start + now.latency_p95_ms / 1000) * 1e9)),
                "status": {"code": 2 if self.random.random() < now.error_rate * 3 else 1},
            }
            spans.append({"resource": self._resource(service), "scopeSpans": [{"spans": [span]}]})
            for called in service.depends_on:
                visit(called, span_id, start + 0.002)

        visit("web-edge", "", at)
        return spans

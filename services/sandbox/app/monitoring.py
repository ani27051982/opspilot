# Author: Animesh Kumar Dubey
"""The monitoring of the estate: it tells the platform about services, changes and broken limits."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime

import httpx

from app.estate import Estate
from app.faults import Change
from app.signing import source_headers

log = logging.getLogger("sandbox.monitoring")
FIRE_AFTER, CLEAR_AFTER = 2, 3  # looks in a row
REPEAT_SECONDS = 30.0
ALERTS = {
    "error_rate": ("HighErrorRate", "CRITICAL", "{value:.1%} of the requests fail"),
    "latency_p95_ms": ("SlowResponses", "CRITICAL", "95% of the answers take up to {value:.0f} ms"),
    "cpu": ("HighCpu", "WARNING", "The processors are {value:.0%} busy"),
    "memory": ("HighMemory", "WARNING", "{value:.0%} of the memory is in use"),
    "pool_usage": ("PoolExhausted", "CRITICAL", "All database connections are in use"),
    "queue_lag": ("ConsumerLag", "WARNING", "{value:.0f} messages wait"),
}


def moment(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat().replace("+00:00", "Z")


class Platform:
    """Signed messages to the platform. One that is not taken is sent again at the next look."""

    def __init__(self, url: str, source: str, secret: str, http: httpx.Client) -> None:
        self.url, self.source, self.secret, self.http = url.rstrip("/"), source, secret, http

    def send(self, path: str, key: str, content: dict) -> bool:
        body = json.dumps(content).encode()
        headers = source_headers(self.source, self.secret, path, body)
        headers |= {"Content-Type": "application/json", "Idempotency-Key": key}
        try:
            answer = self.http.post(self.url + path, content=body, headers=headers)
        except httpx.HTTPError as error:
            log.warning("The platform did not answer: %r", error)
            return False
        if answer.is_error:
            log.warning("The platform did not take %s: %s %s", key, answer.status_code, answer.text[:200])
        return answer.is_success


class Monitoring:
    def __init__(self, estate: Estate, platform: Platform, clock: Callable[[], float]) -> None:
        self.estate, self.platform, self.clock = estate, platform, clock
        self.bad: dict[tuple[str, str], int] = {}
        self.good: dict[tuple[str, str], int] = {}
        self.firing: dict[tuple[str, str], tuple[float, float]] = {}  # since when, and when last told
        self.changes: list[tuple[Change, float]] = []
        self.registered = False

    def register(self) -> None:
        for service in self.estate.services.values():
            about = asdict(service)
            content = {key: about[key] for key in ("name", "team", "tier", "language")}
            content["dependsOn"] = list(service.depends_on)
            if not self.platform.send(
                "/api/v1/service-events", f"service-{service.name}-{moment(self.clock())}", content
            ):
                return
        self.registered = True

    def changed(self, change: Change) -> None:
        self.changes.append((change, self.clock()))

    def look(self) -> None:
        if not self.registered:
            self.register()
        while self.changes:
            change, at = self.changes[0]
            content = {
                "service": change.service, "kind": change.kind, "summary": change.summary, "by": change.by,
                "version": change.version, "previousVersion": change.previous_version, "at": moment(at),
            }  # fmt: skip
            if not self.platform.send("/api/v1/change-events", f"change-{change.service}-{moment(at)}", content):
                break
            self.changes.pop(0)
        for service in self.estate.services:
            for signal in self.estate.health(service):
                self._watch(service, signal)

    def _watch(self, service: str, signal: dict) -> None:
        what, now = (service, signal["name"]), self.clock()
        if signal["ok"]:
            self.bad[what], self.good[what] = 0, self.good.get(what, 0) + 1
            if what in self.firing and self.good[what] >= CLEAR_AFTER:
                since, _ = self.firing[what]
                if self._tell(service, signal, "RESOLVED", since, now):
                    del self.firing[what]
            return
        self.good[what], self.bad[what] = 0, self.bad.get(what, 0) + 1
        since, told = self.firing.get(what, (now, float("-inf")))
        if self.bad[what] >= FIRE_AFTER and now - told >= REPEAT_SECONDS:
            if self._tell(service, signal, "FIRING", since, now):
                self.firing[what] = since, now

    def _tell(self, service: str, signal: dict, status: str, since: float, now: float) -> bool:
        name, severity, words = ALERTS[signal["name"]]
        content = {
            "service": service, "name": name, "severity": severity, "status": status,
            "summary": words.format(value=signal["value"]), "value": signal["value"], "limit": signal["limit"],
            "startedAt": moment(since),
        }  # fmt: skip
        return self.platform.send("/api/v1/alerts", f"{service}-{name}-{status}-{moment(now)}", content)

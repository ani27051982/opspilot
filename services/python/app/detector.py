# Author: Animesh Kumar Dubey
"""Asks the anomaly model about every service and tells the platform, like any other monitoring would.

Its alerts are signed and go through the gateway. So the model has no way of its own into the platform,
and an alert of the model and one of a rule about the same service end up in the same incident.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx

from app import telemetry
from app.anomaly import Verdict, Watch
from app.observations import Observations

log = logging.getLogger("opspilot.detector")
PATH = "/api/v1/alerts"
FIRE_AFTER, CLEAR_AFTER = 3, 4  # looks in a row
REPEAT = timedelta(minutes=2)


class Platform:
    def __init__(self, url: str, source: str, secret: str, http: httpx.Client | None = None) -> None:
        self.url, self.source, self.secret = url.rstrip("/") + PATH, source, secret.encode()
        self.http = http or httpx.Client(timeout=5)

    def tell(self, tenant: str, content: dict, key: str) -> bool:
        body, at = json.dumps(content).encode(), str(int(time.time()))
        signature = hmac.new(self.secret, f"{at}.{PATH}.".encode() + body, hashlib.sha256).hexdigest()
        # One source belongs to one company, so each company has a source of its own for the model.
        headers = {"X-Source": f"{self.source}-{tenant}", "X-Signed-At": at, "X-Signature": signature,
                   "Idempotency-Key": key, "Content-Type": "application/json"}  # fmt: skip
        try:
            answer = self.http.post(self.url, content=body, headers=headers)
        except httpx.HTTPError as error:
            log.warning("The platform did not answer: %r", error)
            return False
        if answer.is_error:
            log.warning("The platform did not take an alert: %s %s", answer.status_code, answer.text[:200])
        return answer.is_success


class Detector:
    def __init__(self, store: Observations, watch: Watch, platform: Platform, every: float) -> None:
        self.store, self.watch, self.platform, self.every = store, watch, platform, every
        self.in_a_row: dict[tuple[str, str], int] = {}  # above 0 unusual, below 0 ordinary
        self.firing: dict[tuple[str, str], tuple[datetime, datetime]] = {}

    def look(self, at: datetime) -> int:
        """Returns how many services the model could judge."""
        judged = 0
        for place in self.store.services(at - timedelta(minutes=2)):
            verdict = self.watch.look(*place, at)
            if verdict:
                judged += 1
                self._weigh(place, verdict, at)
        return judged

    def _weigh(self, place: tuple[str, str], verdict: Verdict, at: datetime) -> None:
        count = self.in_a_row.get(place, 0)
        self.in_a_row[place] = max(count, 0) + 1 if verdict.unusual else min(count, 0) - 1
        since, told = self.firing.get(place, (at, datetime.min.replace(tzinfo=UTC)))
        if self.in_a_row[place] >= FIRE_AFTER and at - told >= REPEAT:
            if self._tell(place, verdict, "FIRING", since, at):
                self.firing[place] = since, at
        elif self.in_a_row[place] <= -CLEAR_AFTER and place in self.firing:
            if self._tell(place, verdict, "RESOLVED", since, at):
                del self.firing[place]

    def _tell(self, place: tuple[str, str], verdict: Verdict, status: str, since: datetime, at: datetime) -> bool:
        tenant, service = place
        what = ", ".join(verdict.reasons) or "many signals a little"
        words = f"The anomaly model finds this unusual: {what}" if verdict.unusual else "It looks ordinary again"
        content = {
            "service": service, "name": "UnusualBehaviour", "severity": "WARNING", "status": status, "summary": words,
            "value": verdict.score, "limit": 1.0, "startedAt": since.isoformat(),
        }  # fmt: skip
        return self.platform.tell(tenant, content, f"anomaly-{service}-{status}-{int(at.timestamp())}")

    def run(self, stop: threading.Event) -> None:
        heartbeat = telemetry.Heartbeat("anomalies")
        while not stop.wait(self.every):
            try:
                self.look(datetime.now(UTC))
                heartbeat.beat()
            except Exception:
                log.exception("The services could not be judged this time")

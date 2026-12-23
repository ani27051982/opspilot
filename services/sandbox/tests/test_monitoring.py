# Author: Animesh Kumar Dubey
import hashlib
import hmac
import json

import httpx
import pytest

from app.estate import Estate
from app.faults import start
from app.monitoring import Monitoring, Platform
from app.telemetry_out import Emitter


class Outside:
    """Takes what the sandbox sends."""

    def __init__(self):
        self.seen, self.answer = [], 202
        self.http = httpx.Client(transport=httpx.MockTransport(self.take))

    def take(self, request):
        if self.answer == 0:
            raise httpx.ConnectError("nobody there")
        self.seen.append(request)
        return httpx.Response(self.answer, json={})

    def of(self, path):
        return [json.loads(request.content) for request in self.seen if request.url.path == path]


class Clock:
    now = 1_700_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def outside():
    return Outside()


@pytest.fixture
def monitoring(outside):
    clock = Clock()
    return Monitoring(Estate(), Platform("http://platform/", "estate", "secret", outside.http), clock)


def looks(monitoring, count):
    for _ in range(count):
        monitoring.clock.now += 5
        monitoring.look()


def test_messages_are_signed(outside, monitoring):
    monitoring.look()
    request = outside.seen[0]
    signed = f"{request.headers['X-Signed-At']}.{request.url.path}.".encode() + request.content
    assert request.headers["X-Signature"] == hmac.new(b"secret", signed, hashlib.sha256).hexdigest()
    assert request.headers["X-Source"] == "estate"
    services = outside.of("/api/v1/service-events")
    assert len(services) == 11
    assert services[1] == {"name": "checkout-api", "team": "payments", "tier": 1, "language": "Java",
                           "dependsOn": ["payments-gateway", "inventory-api", "orders-db"]}  # fmt: skip
    monitoring.look()
    assert len(outside.of("/api/v1/service-events")) == 11


def test_a_broken_limit_fires_repeats_and_clears(outside, monitoring):
    monitoring.changed(start(monitoring.estate, "BAD_DEPLOY"))
    looks(monitoring, 1)
    assert outside.of("/api/v1/change-events")[0]["version"] == "v2.18.4"
    assert outside.of("/api/v1/alerts") == [], "once is not enough"
    looks(monitoring, 1)
    alerts = outside.of("/api/v1/alerts")
    assert {(a["service"], a["name"]) for a in alerts} == {
        ("checkout-api", "HighErrorRate"), ("checkout-api", "SlowResponses"),
        ("web-edge", "HighErrorRate"), ("web-edge", "SlowResponses"),
    }  # fmt: skip
    assert {a["status"] for a in alerts} == {"FIRING"}
    looks(monitoring, 5)
    assert len(outside.of("/api/v1/alerts")) == 4, "not at every look"
    looks(monitoring, 1)
    assert len(outside.of("/api/v1/alerts")) == 8
    monitoring.estate.services["checkout-api"].version = "v2.18.3"
    looks(monitoring, 2)
    assert len(outside.of("/api/v1/alerts")) == 8
    looks(monitoring, 1)
    resolved = [a for a in outside.of("/api/v1/alerts") if a["status"] == "RESOLVED"]
    assert len(resolved) == 4
    assert resolved[0]["startedAt"] == alerts[0]["startedAt"]
    looks(monitoring, 20)
    assert len(outside.of("/api/v1/alerts")) == 12


@pytest.mark.parametrize("answer", [0, 503])
def test_what_the_platform_did_not_take_is_sent_again(outside, monitoring, answer):
    outside.answer = answer
    monitoring.changed(start(monitoring.estate, "BAD_DEPLOY"))
    looks(monitoring, 3)
    assert not monitoring.registered
    assert monitoring.changes and not monitoring.firing
    outside.answer = 202
    outside.seen.clear()
    looks(monitoring, 1)
    assert monitoring.registered
    assert len(outside.of("/api/v1/change-events")) == 1
    assert len(outside.of("/api/v1/alerts")) == 4
    monitoring.estate.services["checkout-api"].version = "v2.18.3"
    outside.answer = answer
    looks(monitoring, 3)
    assert monitoring.firing
    outside.answer = 202
    looks(monitoring, 1)
    assert not monitoring.firing


@pytest.mark.parametrize("kind, service, said", [
    ("BAD_DEPLOY", "checkout-api", "PriceCalculator: timeout"),
    ("POOL_EXHAUSTED", "inventory-api", "pool size 8, all in use"),
    ("MEMORY_LEAK", "identity-edge", "GC overhead"),
    ("TRAFFIC_SPIKE", "catalog-api", "request queue is growing"),
    ("CONSUMER_LAG", "ledger-stream", "messages behind"),
    ("DEPENDENCY_DOWN", "identity-edge", "call to users-db failed"),
])  # fmt: skip
def test_the_telemetry_tells_the_story(outside, kind, service, said):
    estate = Estate()
    start(estate, kind)
    emitter = Emitter("http://collector/", "northwind", outside.http)
    estate.advance(5)
    emitter.send(estate, 1_700_000_000.0)
    estate.advance(160)
    emitter.send(estate, 1_700_000_165.0)

    def named(entry):
        return {a["key"]: a["value"]["stringValue"] for a in entry["resource"]["attributes"]}

    early, late = outside.of("/v1/logs")
    lines = [
        record["body"]["stringValue"]
        for entry in late["resourceLogs"]
        if named(entry)["service.name"] == service
        for record in entry["scopeLogs"][0]["logRecords"]
    ]
    assert any(said in line for line in lines), lines
    started = [r["body"]["stringValue"] for e in early["resourceLogs"] for r in e["scopeLogs"][0]["logRecords"]]
    assert any(line.startswith("started version") for line in started) == ("DEPLOY" in kind or "LEAK" in kind)

    metrics = outside.of("/v1/metrics")[1]["resourceMetrics"]
    assert len(metrics) == 11
    assert named(metrics[0])["opspilot.tenant"] == "northwind"
    names = {m["name"] for m in metrics[0]["scopeMetrics"][0]["metrics"]}
    assert names == {"request_rate", "error_rate", "latency_p95_ms", "cpu", "memory", "pool_usage", "queue_lag",
                     "restarts", "replicas"}  # fmt: skip
    spans = [e["scopeSpans"][0]["spans"][0] for e in outside.of("/v1/traces")[1]["resourceSpans"]]
    assert len({span["traceId"] for span in spans}) == 1
    assert [span["parentSpanId"] for span in spans].count("") == 1

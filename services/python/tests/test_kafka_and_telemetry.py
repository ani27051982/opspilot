# Author: Animesh Kumar Dubey
"""Kafka against a real broker, sign-in at managed Kafka, breakers and what the service reports."""

from __future__ import annotations

import base64
import datetime
import json
import logging
import runpy
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from confluent_kafka import KafkaException
from confluent_kafka.admin import AdminClient, NewTopic
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.metrics import _internal as metrics_internal
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util._once import Once
from testcontainers.kafka import RedpandaContainer

from app import kafka, telemetry, topics, worker
from app.resilience import Guard, Unavailable
from tests.conftest import event


@pytest.fixture(scope="module")
def broker():
    with RedpandaContainer("redpandadata/redpanda:v24.3.11") as box:
        yield box.get_bootstrap_server()


def test_the_topics_are_made_once(broker, monkeypatch):
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", broker)
    assert len(topics.main()) == len(topics.TOPICS)
    assert topics.main() == []
    runpy.run_path(topics.__file__, run_name="__main__")
    found = AdminClient({"bootstrap.servers": broker}).list_topics(timeout=10).topics
    assert len(found["opspilot.incidents"].partitions) == topics.PARTITIONS
    monkeypatch.setattr(topics, "TOPICS", ("more-copies-than-brokers",))
    monkeypatch.setenv("KAFKA_TOPIC_COPIES", "3")
    with pytest.raises(KafkaException):
        topics.main()


def test_a_worker_with_a_real_broker(broker, monkeypatch):
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", broker)
    admin = AdminClient({"bootstrap.servers": broker})
    admin.create_topics([NewTopic("in", 1, 1)])["in"].result(30)
    producer = kafka.producer()
    for number in range(5):
        kafka.send_and_wait(producer, "in", json.dumps(event("x", {}, number)).encode(), b"k")
    kafka.send_and_wait(producer, "in", b"rubbish", b"k")
    seen, stop, failures = [], threading.Event(), iter([OSError("away")])

    def handle(events):
        for error in failures:
            raise error
        seen.extend(e["eventId"] for e in events)

    part = worker.Worker("real", ["in"], handle, kafka.consumer("g"), producer, batch=10)
    part.pause = 0.1
    thread = threading.Thread(target=part.run, args=(stop,))
    thread.start()
    until = time.monotonic() + 60
    while len(set(seen)) < 5 and time.monotonic() < until:
        time.sleep(0.1)
    stop.set()
    thread.join(30)
    assert seen == [f"x-{i}" for i in range(5)]
    dead = kafka.consumer("dead")
    dead.subscribe([worker.DEAD_LETTER])
    messages = []
    while not messages and time.monotonic() < until:
        messages = dead.consume(1, 1.0)
    dead.close()
    assert messages[0].value() == b"rubbish"


def test_a_failed_batch_is_read_again_after_a_restart(broker, monkeypatch):
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", broker)
    admin = AdminClient({"bootstrap.servers": broker})
    admin.create_topics([NewTopic("two", 2, 1)])["two"].result(30)
    producer = kafka.producer()
    for part in range(2):
        for number in range(4):
            body = json.dumps(event("x", {}, f"{part}-{number}")).encode()
            producer.produce("two", body, partition=part)
    assert producer.flush(10) == 0
    failed, done, stop = [], [], SimpleNamespace(wait=lambda _: None)

    def handle(events):
        ids = [e["eventId"] for e in events]
        if not failed:
            failed.extend(ids)
            raise OSError("away")
        done.extend(ids)

    until = time.monotonic() + 60
    first = worker.Worker("two", ["two"], handle, kafka.consumer("two"), producer, batch=4)
    while not done and time.monotonic() < until:
        first.round(stop)  # the first batch fails, and the next one that works is from the other partition
    first.consumer.close()
    second = worker.Worker("two", ["two"], handle, kafka.consumer("two"), producer, batch=4)
    while len(done) < 8 and time.monotonic() < until:
        second.round(stop)
    second.consumer.close()
    assert sorted(done) == [f"x-{part}-{number}" for part in range(2) for number in range(4)]


def test_a_broker_that_does_not_answer_is_an_error(monkeypatch):
    client = SimpleNamespace(produce=lambda *_, **__: None, flush=lambda _: 1)
    with pytest.raises(kafka.DeliveryError, match="no answer"):
        kafka.send_and_wait(client, "t", b"", None)


def test_kafka_sign_in():
    assert kafka.client_config({})["security.protocol"] == "PLAINTEXT"
    plain = kafka.client_config({"KAFKA_SECURITY_PROTOCOL": "SASL_SSL", "KAFKA_SASL_USERNAME": "u",
                                 "KAFKA_SASL_PASSWORD": "p"})  # fmt: skip
    assert (plain["sasl.mechanism"], plain["sasl.username"], plain["sasl.password"]) == ("PLAIN", "u", "p")
    for mechanism, token in kafka.CLOUD_TOKENS.items():
        cloud = kafka.client_config({"KAFKA_SECURITY_PROTOCOL": "SASL_SSL", "KAFKA_SASL_MECHANISM": mechanism})
        assert cloud["oauth_cb"] is token and "sasl.password" not in cloud


def test_the_tokens_of_two_clouds(monkeypatch):
    import google.auth
    from aws_msk_iam_sasl_signer import MSKAuthTokenProvider

    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    monkeypatch.setattr(MSKAuthTokenProvider, "generate_auth_token", lambda region: (region, 5000))
    assert kafka.aws_token("") == ("eu-west-1", 5.0)
    ends = datetime.datetime(2030, 1, 1)
    credentials = SimpleNamespace(refresh=lambda _: None, expiry=ends, service_account_email="a@b", token="secret")
    monkeypatch.setattr(google.auth, "default", lambda scopes: (credentials, "project"))
    token, until = kafka.google_token("")
    header, claims, inner = (base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)) for p in token.split("."))
    assert json.loads(header)["alg"] == "GOOG_OAUTH2_TOKEN" and json.loads(claims)["sub"] == "a@b"
    assert inner == b"secret" and until == ends.replace(tzinfo=datetime.UTC).timestamp()


def test_a_guard_opens_rests_and_recovers():
    guard, calls = Guard("thing", failures=2, open_for=0.2, at_once=1), []

    def fail():
        calls.append(1)
        raise httpx.ConnectError("refused")

    for _ in range(4):
        with pytest.raises(Unavailable):
            guard.call(fail)
    assert guard.open and len(calls) == 2
    time.sleep(0.25)
    assert guard.call(lambda: "back") == "back" and not guard.open
    with pytest.raises(Unavailable, match="too many"):
        guard.call(lambda: guard.call(lambda: 1))


def at_the_same_time(guard, calls):
    """Runs the calls in threads of their own. Returns how each one ended, and how long all of them took."""
    ends, began = [], time.monotonic()

    def one(fn):
        try:
            ends.append(guard.call(fn))
        except Unavailable as error:
            ends.append(str(error))

    threads = [threading.Thread(target=one, args=(fn,)) for fn in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return ends, time.monotonic() - began


def test_calls_behind_a_guard_run_side_by_side():
    together = threading.Barrier(3, timeout=5)  # breaks when they come one after the other
    ends, _ = at_the_same_time(Guard("thing", failures=3, open_for=60, at_once=3), [together.wait] * 3)
    assert sorted(ends) == [0, 1, 2]


def test_a_breaker_counts_calls_that_run_side_by_side():
    guard, together = Guard("thing", failures=2, open_for=60, at_once=4), threading.Barrier(4, timeout=5)

    def fail():
        together.wait()
        raise httpx.ConnectError("refused")

    def late():
        together.wait()
        time.sleep(0.3)
        return "late"

    ends, _ = at_the_same_time(guard, [fail, fail, fail, late])
    assert guard.open and "late" in ends, "an answer counts, also when others have failed since"


def test_after_the_rest_one_call_tries_and_nobody_waits_for_it():
    guard, trying = Guard("thing", failures=1, open_for=0.05, at_once=4), threading.Event()
    with pytest.raises(Unavailable):
        guard.call(lambda: {}["nothing"])
    time.sleep(0.1)
    answer = threading.Event()
    trial = threading.Thread(target=guard.call, args=(lambda: (trying.set(), answer.wait(5)),))
    trial.start()
    assert trying.wait(5)
    began = time.monotonic()
    with pytest.raises(Unavailable, match="resting"):
        guard.call(lambda: "too early")
    assert time.monotonic() - began < 1
    answer.set()
    trial.join()
    assert guard.call(lambda: "back") == "back"


class Metrics(MetricExporter):
    batches: list = []

    def export(self, metrics_data, timeout_millis=10_000, **_):
        Metrics.batches.append(metrics_data)
        return MetricExportResult.SUCCESS

    def force_flush(self, timeout_millis=10_000):
        return True

    def shutdown(self, timeout_millis=30_000, **_):
        return None


def forget_providers() -> None:
    """OpenTelemetry allows one provider for each process, and a test needs its own."""
    trace._TRACER_PROVIDER_SET_ONCE, trace._TRACER_PROVIDER = Once(), None
    metrics_internal._METER_PROVIDER_SET_ONCE, metrics_internal._METER_PROVIDER = Once(), None


def test_nothing_is_sent_without_a_collector(monkeypatch):
    monkeypatch.delenv(telemetry.ENDPOINT, raising=False)
    assert telemetry.configure("x", FastAPI()) is False
    telemetry.shut_down()


@pytest.mark.parametrize("with_logs", [True, False])
def test_traces_metrics_and_logs_reach_the_collector(monkeypatch, with_logs):
    spans, lines = InMemorySpanExporter(), InMemoryLogRecordExporter()
    Metrics.batches.clear()
    forget_providers()
    handlers = list(logging.getLogger().handlers)
    monkeypatch.setenv(telemetry.ENDPOINT, "http://collector:4318")
    monkeypatch.setenv("OTEL_LOGS_ENABLED", str(with_logs).lower())
    monkeypatch.setattr(telemetry, "OTLPSpanExporter", lambda: spans)
    monkeypatch.setattr(telemetry, "OTLPMetricExporter", Metrics)
    monkeypatch.setattr(telemetry, "OTLPLogExporter", lambda: lines)
    app = FastAPI() if with_logs else None
    assert telemetry.configure("opspilot-agents", app)
    if app:

        @app.get("/ping")
        def ping():
            logging.getLogger("opspilot.test").warning("inside")
            return {}

        TestClient(app).get("/ping")
    telemetry.Heartbeat("w").beat()
    telemetry.shut_down()
    logging.getLogger().handlers[:] = handlers
    forget_providers()
    names = {
        metric.name: metric
        for batch in Metrics.batches
        for resource in batch.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
    }
    if with_logs:
        assert "GET /ping" in [span.name for span in spans.get_finished_spans()]
        line = next(r for r in lines.get_finished_logs() if r.log_record.body == "inside")
        assert line.log_record.trace_id
    points = {p.attributes["of"]: p.value for p in names["opspilot_worker_idle_seconds"].data.data_points}
    assert 0 <= points["w"] < 5
    up = names["opspilot_up"].data.data_points[0]
    assert (up.attributes["of"], up.value) == ("opspilot-agents", 1.0), "also when nobody calls it"

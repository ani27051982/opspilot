# Author: Animesh Kumar Dubey
"""The background parts: batches, broken messages, things that are away, and what each part does."""

from __future__ import annotations

import json
import runpy
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app import worker
from app.anomaly import AnomalyModel, Verdict, Watch
from app.config import Settings
from app.detector import Detector, Platform
from app.evaluation import CASES, RecordedTools, ReferenceModel
from app.investigation import Investigator
from app.kafka import DeliveryError
from app.knowledge import PgKnowledge, seeds
from app.resilience import Unavailable
from tests.conftest import event, observe


class Message:
    def __init__(self, body, offset=0, error=None):
        self.body = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        self.number, self.problem = offset, error

    def error(self):
        return self.problem

    def value(self):
        return self.body

    def key(self):
        return b"k"

    def topic(self):
        return "t"

    def partition(self):
        return 0

    def offset(self):
        return self.number


class Consumer:
    def __init__(self, *batches):
        self.batches, self.commits, self.seeks, self.closed = list(batches), 0, [], False
        self.behind = []

    def subscribe(self, topics):
        self.topics = topics

    def consume(self, number, timeout):
        return self.batches.pop(0) if self.batches else []

    def commit(self, *, offsets, asynchronous):
        self.commits += 1
        self.behind = [(place.topic, place.partition, place.offset) for place in offsets]

    def seek(self, partition):
        self.seeks.append(partition.offset)

    def close(self):
        self.closed = True


class Producer:
    def __init__(self, broken=False):
        self.sent, self.broken = [], broken

    def produce(self, topic, value, key, on_delivery):
        self.sent.append((topic, value, key))
        on_delivery("refused" if self.broken else None, None)

    def flush(self, timeout):
        return 0


def a_worker(handle, *batches, producer=None):
    consumer = Consumer(*batches)
    return worker.Worker("test", ["t"], handle, consumer, producer or Producer()), consumer


def test_a_batch_is_committed_after_its_work():
    seen, stop = [], threading.Event()
    part, consumer = a_worker(seen.append, [Message(event("x", {}))])
    really = part.round

    def once(stop):
        really(stop)
        if not consumer.batches:
            stop.set()

    part.round = once
    part.run(stop)
    assert [e["type"] for e in seen[0]] == ["x"] and consumer.commits == 1 and consumer.closed


def test_broken_messages_go_aside_and_the_others_go_on(caplog):
    seen, producer = [], Producer()

    def handle(events):
        if any(e["type"] == "bad" for e in events):
            raise ValueError("cannot use it")
        seen.extend(e["type"] for e in events)

    batch = [Message(b"{"), Message(event("good", {}), 1), Message(event("bad", {}), 2), Message(None, 3)]
    batch += [Message(None, 4, error="lost a partition"), Message({"type": "half"}, 5)]
    part, consumer = a_worker(handle, batch, [Message(b"[]")], producer=producer)
    part.round(threading.Event())
    assert seen == ["good"] and consumer.commits == 1
    assert [topic for topic, _, _ in producer.sent] == ["opspilot.dead-letter"] * 4
    assert "lost a partition" in caplog.text
    part.round(threading.Event())  # nothing usable at all
    part.round(threading.Event())  # nothing there
    assert consumer.commits == 2


def test_a_service_that_is_away_is_waited_for():
    answers, waits = iter([OSError("away"), OSError("away"), None]), []

    def handle(events):
        if error := next(answers):
            raise error

    batch = [Message(event("x", {}), 8), Message(event("x", {}), 7)]
    part, consumer = a_worker(handle, batch, batch, batch)
    stop = SimpleNamespace(wait=waits.append)
    part.round(stop)
    part.round(stop)
    assert consumer.commits == 0 and consumer.seeks == [7, 7] and waits == [1.0, 2.0]
    part.round(stop)
    assert consumer.commits == 1 and part.pause == 1.0
    assert consumer.behind == [("t", 0, 9)], "only what was done, and not whatever was read last"


def test_a_message_is_not_dropped_when_the_dead_letter_topic_is_away():
    part, consumer = a_worker(lambda _: None, [Message(b"{", 4)], producer=Producer(broken=True))
    part.round(SimpleNamespace(wait=lambda _: None))
    assert consumer.commits == 0 and consumer.seeks == [4]
    with pytest.raises(DeliveryError):
        worker.kafka.send_and_wait(Producer(broken=True), "t", b"", None)


def incident():
    return json.loads((CASES / "bad-deploy.json").read_text())


def sent(producer):
    return [(topic, json.loads(value), key) for topic, value, key in producer.sent]


def test_an_incident_is_investigated_and_each_step_is_told(pool):
    case, producer = incident(), Producer()
    agents = Investigator(RecordedTools(case["tools"], seeds()), ReferenceModel())
    handle = worker.Incidents(agents, PgKnowledge(pool), producer)
    handle([event("incident.investigate", {"runId": "r-1", "incident": case["incident"]})])
    told = sent(producer)
    assert {topic for topic, _, _ in told} == {"opspilot.investigations"}
    assert [body["kind"] for _, body, _ in told] == ["step"] * 6 + ["result"]
    last = told[-1][1]
    assert (last["tenant"], last["incidentId"], last["runId"]) == ("northwind", "eval-bad-deploy", "r-1")
    assert last["result"]["status"] == "DONE" and told[0][2] == b"eval-bad-deploy"


def test_an_investigation_that_cannot_finish_says_so(pool):
    class Away:
        def run(self, *_):
            raise Unavailable("the model rests")

    producer = Producer()
    handle = worker.Incidents(Away(), PgKnowledge(pool), producer)
    handle([event("incident.investigate", {"runId": "r-1", "incident": incident()["incident"]})])
    [(_, body, _)] = sent(producer)
    assert (body["kind"], body["reason"]) == ("failed", "the model rests")


def test_a_batch_that_fails_leaves_nothing_running(pool):
    """It is read again at once, and the same investigation must not run twice at the same time."""
    running, twice, asked = set(), [], []

    class Slow:
        def run(self, run_id, *_):
            asked.append(run_id)
            if run_id == "breaks":
                raise OSError("the database went away")
            if run_id in running:
                twice.append(run_id)
            running.add(run_id)
            time.sleep(0.3)
            running.discard(run_id)
            return {"status": "DONE"}

    batch = [Message(event("incident.investigate", {"runId": run, "incident": incident()["incident"]}), place)
             for place, run in enumerate(["breaks", "slow"])]  # fmt: skip
    part, consumer = a_worker(worker.Incidents(Slow(), PgKnowledge(pool), Producer()), batch, batch)
    for _ in range(2):
        part.round(SimpleNamespace(wait=lambda _: None))
    assert sorted(asked) == ["breaks", "breaks", "slow", "slow"] and twice == []


def test_what_the_database_can_never_store_goes_aside(pool):
    closed = {"number": "INC-8", "service": "shop", "title": "a\0b", "outcome": "FIXED"}
    producer = Producer()
    part, consumer = a_worker(worker.Incidents(None, PgKnowledge(pool), producer),
                              [Message(event("incident.closed", closed))], producer=producer)  # fmt: skip
    part.round(threading.Event())
    assert [topic for topic, _, _ in producer.sent] == ["opspilot.dead-letter"] and consumer.commits == 1


def test_closed_incidents_teach_and_others_pass(pool):
    store = PgKnowledge(pool)
    closed = {"number": "INC-7", "service": "shop", "title": "Slow", "outcome": "FIXED", "rootCause": "BAD_DEPLOY"}
    worker.Incidents(None, store, Producer())([event("incident.closed", closed), event("change.finished", {})])
    assert store.search("northwind", "slow shop", ["incident"], 3)[0].document.outcome == "FIXED"


def test_the_catalog_and_the_changes_find_their_places(graph, store, tenant):
    about = {"name": "shop", "team": "t", "tier": 1, "language": "Go", "dependsOn": ["db"], "revision": 1}
    now = datetime.now(UTC)
    change = {"service": "shop", "kind": "DEPLOY", "at": now.isoformat(), "version": "v2", "summary": "s", "by": "ci"}
    worker.Catalog(graph, store)([
        event("service.saved", about, tenant=tenant), event("service.changed", change, tenant=tenant),
        event("change.finished", {}, tenant=tenant),
    ])  # fmt: skip
    assert graph.about(tenant, "shop")["calls"] == ["db"]
    assert [c["version"] for c in store.changes(tenant, [], now - timedelta(minutes=1))] == ["v2"]


class Outside:
    def __init__(self):
        self.seen, self.answer = [], 202
        self.http = httpx.Client(transport=httpx.MockTransport(self.take))

    def take(self, request):
        if self.answer == 0:
            raise httpx.ConnectError("nobody there")
        if self.answer < 300:
            self.seen.append((request.headers, json.loads(request.content)))
        return httpx.Response(self.answer)


class Judge:
    """Says what it is told."""

    def __init__(self, *verdicts):
        self.verdicts = list(verdicts)

    def look(self, tenant, service, at):
        return self.verdicts.pop(0)


BAD, GOOD = Verdict(4.0, ["response time"]), Verdict(0.3, [])


def detector(store, outside, *verdicts):
    platform = Platform("http://platform/", "anomaly-model", "secret", outside.http)
    return Detector(SimpleNamespace(services=lambda since: [("northwind", "shop")]), Judge(*verdicts), platform, 0.001)


def test_the_model_raises_and_takes_back_an_alert():
    outside = Outside()
    verdicts = [GOOD, BAD, BAD, GOOD, BAD, BAD, BAD, BAD, BAD, GOOD, GOOD, GOOD, GOOD, GOOD, None]
    part = detector(None, outside, *verdicts)
    at = datetime(2026, 12, 9, 12, tzinfo=UTC)
    judged = [part.look(at + timedelta(seconds=50 * n)) for n in range(len(verdicts))]
    assert judged == [1] * 14 + [0]
    told = [(body["status"], body["summary"]) for _, body in outside.seen]
    assert told == [
        ("FIRING", "The anomaly model finds this unusual: response time"),
        ("RESOLVED", "It looks ordinary again"),
    ]
    headers, body = outside.seen[0]
    assert headers["X-Source"] == "anomaly-model-northwind" and len(headers["X-Signature"]) == 64
    assert outside.seen[1][1]["startedAt"] == body["startedAt"]


@pytest.mark.parametrize("answer", [0, 503])
def test_an_alert_that_was_not_taken_is_told_again(answer):
    outside = Outside()
    outside.answer = answer
    part = detector(None, outside, *[BAD] * 4, *[GOOD] * 5)
    at = datetime(2026, 12, 9, 12, tzinfo=UTC)
    for n in range(3):
        part.look(at + timedelta(seconds=15 * n))
    assert outside.seen == [] and not part.firing
    outside.answer = 202
    part.look(at + timedelta(seconds=60))
    assert part.firing
    outside.answer = answer
    for n in range(4):
        part.look(at + timedelta(seconds=75 + 15 * n))
    assert part.firing
    outside.answer = 202
    part.look(at + timedelta(seconds=150))
    assert not part.firing and len(outside.seen) == 2


def test_the_detector_goes_on_after_an_error(caplog):
    part, stop, looks = detector(None, Outside()), threading.Event(), []

    def look(at):
        looks.append(at)
        if len(looks) == 1:
            raise OSError("no ClickHouse")
        stop.set()

    part.look = look
    part.run(stop)
    assert len(looks) == 2 and "could not be judged" in caplog.text


def test_the_model_finds_real_trouble(store, tenant):
    outside = Outside()
    observe(store, tenant, "shop", {"error_rate": 0.2, "latency_p95_ms": 500})
    observe(store, tenant, "calm")
    platform = Platform("http://platform", "anomaly-model", "secret", outside.http)
    part = Detector(store, Watch(store, AnomalyModel.load()), platform, 1)
    for _ in range(3):
        part.look(datetime.now(UTC))
    assert [body["service"] for headers, body in outside.seen if headers["X-Source"].endswith(tenant)] == ["shop"]


def test_every_part_can_be_built_and_started(monkeypatch, database_url, redis_url, clickhouse_url, neo4j_url, tmp_path):
    settings = Settings.read({
        "DATABASE_URL": database_url, "REDIS_URL": redis_url, "CLICKHOUSE_URL": clickhouse_url, "NEO4J_URL": neo4j_url,
        "NEO4J_PASSWORD": "test-only-1", "LAKEHOUSE_URL": str(tmp_path / "lake"),
    })  # fmt: skip
    monkeypatch.setattr(worker.kafka, "consumer", lambda group: Consumer())
    monkeypatch.setattr(worker.kafka, "producer", Producer)
    parts = {name: worker.build(name, settings) for name in
             ("telemetry", "catalog", "investigations", "history", "anomalies")}  # fmt: skip
    assert parts["telemetry"].consumer.topics == worker.TELEMETRY
    assert parts["telemetry"].read({"any": 1}) == {"any": 1}
    assert parts["investigations"].batch == worker.AT_ONCE
    parts["investigations"].handle.investigator.model.budget.check("northwind")
    with pytest.raises(SystemExit, match="no part called"):
        worker.build("dance", settings)

    ran = []
    monkeypatch.setattr(worker, "build", lambda part, _: SimpleNamespace(run=lambda stop: ran.append((part, stop))))
    handlers = {}
    monkeypatch.setattr(worker.signal, "signal", lambda number, handler: handlers.update({number: handler}))
    worker.main(["telemetry"])
    [(part, stop)] = ran
    next(iter(handlers.values()))()
    assert part == "telemetry" and stop.is_set()
    monkeypatch.setattr("sys.argv", ["worker", "dance"])
    with pytest.raises(SystemExit):
        runpy.run_path(str(Path(worker.__file__)), run_name="__main__")

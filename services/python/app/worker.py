# Author: Animesh Kumar Dubey
"""The background work, each part a process of its own: ``python -m app.worker <part>``.

- telemetry: brings metrics, logs and traces from Kafka to ClickHouse
- catalog: keeps the map of services in Neo4j and the changes in ClickHouse up to date
- investigations: lets the agents look into new incidents, and remembers how old ones ended
- history: loads events into the lakehouse
- anomalies: asks the anomaly model about every service and raises an alert
"""

from __future__ import annotations

import json
import logging
import signal
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any

from confluent_kafka import TopicPartition
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import DataError

from app import database, kafka, telemetry
from app.anomaly import AnomalyModel, Watch
from app.config import Settings
from app.dependencies import Dependencies
from app.detector import Detector, Platform
from app.ingest import Ingest, change_row
from app.investigation import Investigator
from app.knowledge import KnowledgeStore, closed_incident, open_store, seeds
from app.lakehouse import open_lakehouse
from app.model import Budget, GatewayModel
from app.observations import Observations
from app.resilience import Unavailable
from app.security import ServiceToken
from app.tool_client import Tools

log = logging.getLogger("opspilot.worker")
INCIDENTS, CHANGES, CATALOG = "opspilot.incidents", "opspilot.changes", "opspilot.catalog"
TELEMETRY = ["opspilot.telemetry.metrics", "opspilot.telemetry.logs", "opspilot.telemetry.traces"]
INVESTIGATIONS, DEAD_LETTER = "opspilot.investigations", "opspilot.dead-letter"
BROKEN = (ValueError, KeyError, TypeError, DataError)  # a message like this never gets better
AT_ONCE = 3


def envelope(event: dict) -> dict:
    return {key: event[key] for key in ("eventId", "type", "at", "tenant", "data")}


class Worker:
    """Reads batches and commits them once they are done.

    A batch that fails because something is away is read again after a pause. A message that is
    wrong in itself goes to the dead-letter topic, so that it cannot hold up the others.
    """

    def __init__(
        self,
        name: str,
        topics: list[str],
        handle: Callable[[list[dict]], None],
        consumer: kafka.Consumer,
        producer: kafka.Producer,
        batch: int = 1,
        read: Callable[[Any], dict] = envelope,
    ) -> None:
        self.name, self.handle, self.batch, self.read = name, handle, batch, read
        self.consumer, self.producer = consumer, producer
        self.heartbeat = telemetry.Heartbeat(name)
        self.pause = 1.0
        consumer.subscribe(topics)

    def run(self, stop: threading.Event) -> None:
        try:
            while not stop.is_set():
                self.round(stop)
        finally:
            self.consumer.close()

    def round(self, stop: threading.Event) -> None:
        batch = self.consumer.consume(self.batch, 1.0)
        messages = [message for message in batch if self._usable(message)]
        try:
            if messages:
                self._handle(messages)
                self.consumer.commit(offsets=self._behind(messages), asynchronous=False)
                telemetry.messages.add(len(messages), {"worker": self.name, "result": "done"})
            self.pause = 1.0
            self.heartbeat.beat()
        except Exception:
            log.exception("%s could not work through a batch; it tries again in %.0f s", self.name, self.pause)
            telemetry.messages.add(len(messages), {"worker": self.name, "result": "again"})
            self._back_to(messages)
            stop.wait(self.pause)
            self.pause = min(self.pause * 2, 30.0)

    def _usable(self, message: kafka.Message) -> bool:
        if message.error():
            log.warning("Kafka says: %s", message.error())
            return False
        return True

    def _handle(self, messages: list[kafka.Message]) -> None:
        events = [(message, event) for message in messages if (event := self._read(message)) is not None]
        if not events:
            return
        try:
            self.handle([event for _, event in events])
        except BROKEN:
            # One of them is wrong. Alone, each shows whether it is the one.
            for message, event in events:
                try:
                    self.handle([event])
                except BROKEN as error:
                    self._dead(message, error)

    def _read(self, message: kafka.Message) -> dict | None:
        try:
            return self.read(json.loads(message.value() or b""))
        except BROKEN as error:
            self._dead(message, error)
            return None

    def _dead(self, message: kafka.Message, error: Exception) -> None:
        log.warning("A message on %s cannot be used: %r", message.topic(), error)
        kafka.send_and_wait(self.producer, DEAD_LETTER, message.value() or b"", message.key())
        telemetry.messages.add(1, {"worker": self.name, "result": "dead"})

    @staticmethod
    def _behind(messages: list[kafka.Message]) -> list[TopicPartition]:
        """The places after these messages. Without them Kafka would commit whatever was read last, also in a
        partition whose messages failed and have to be read again."""
        last: dict[tuple[str, int], int] = {}
        for message in messages:
            place = (message.topic(), message.partition())
            last[place] = max(last.get(place, message.offset()), message.offset())
        return [TopicPartition(topic, partition, offset + 1) for (topic, partition), offset in last.items()]

    def _back_to(self, messages: list[kafka.Message]) -> None:
        first: dict[tuple[str, int], int] = {}
        for message in messages:
            place = (message.topic(), message.partition())
            first[place] = min(first.get(place, message.offset()), message.offset())
        for (topic, partition), offset in first.items():
            self.consumer.seek(TopicPartition(topic, partition, offset))


class Catalog:
    """Services go to the map, and what was deployed or changed goes next to the signals."""

    def __init__(self, graph: Dependencies, store: Observations) -> None:
        self.graph, self.store = graph, store

    def __call__(self, events: list[dict]) -> None:
        for event in events:
            if event["type"] == "service.saved":
                self.graph.put(event["tenant"], event["data"])
        self.store.add("change", [change_row(event) for event in events if event["type"] == "service.changed"])


class Incidents:
    """Investigates opened incidents, a few at a time, and learns from closed ones."""

    def __init__(self, investigator: Investigator, store: KnowledgeStore, producer: kafka.Producer) -> None:
        self.investigator, self.store, self.producer = investigator, store, producer
        self.threads = ThreadPoolExecutor(AT_ONCE, thread_name_prefix="investigation")

    def __call__(self, events: list[dict]) -> None:
        started = [self.threads.submit(self._one, event) for event in events]
        wait(started)  # all of them, or one would still run when a failed batch is read again
        for done in started:
            done.result()

    def _one(self, event: dict) -> None:
        tenant, data = event["tenant"], event["data"]
        if event["type"] == "incident.closed":
            self.store.add([closed_incident(tenant, data)])
        elif event["type"] == "incident.investigate":
            self._investigate(tenant, data["runId"], data["incident"])

    def _investigate(self, tenant: str, run_id: str, incident: dict) -> None:
        def tell(**content: Any) -> None:
            body = {"tenant": tenant, "incidentId": incident["id"], "runId": run_id, **content}
            kafka.send_and_wait(self.producer, INVESTIGATIONS, json.dumps(body).encode(), incident["id"].encode())

        try:
            result = self.investigator.run(run_id, tenant, incident, lambda step: tell(kind="step", step=step))
        except Unavailable as error:
            log.warning("The investigation of %s ended early: %s", incident["number"], error)
            telemetry.investigations.add(1, {"result": "FAILED"})
            tell(kind="failed", reason=str(error))
            return
        telemetry.investigations.add(1, {"result": result["status"]})
        tell(kind="result", result=result)


def build(part: str, settings: Settings):
    """Everything one part needs, ready to run."""
    if part == "telemetry":
        store = Observations(settings.clickhouse_url)
        store.prepare()
        return Worker(part, TELEMETRY, Ingest(store), kafka.consumer("opspilot-telemetry"), kafka.producer(),
                      batch=100, read=dict)  # fmt: skip
    if part == "catalog":
        store = Observations(settings.clickhouse_url)
        store.prepare()
        graph = Dependencies(settings.neo4j_url, settings.neo4j_user, settings.neo4j_password)
        graph.prepare()
        return Worker(part, [CATALOG, CHANGES], Catalog(graph, store), kafka.consumer("opspilot-catalog"),
                      kafka.producer(), batch=50)  # fmt: skip
    if part == "investigations":
        pool = database.connect(settings.database_url)
        database.prepare(pool)
        store = open_store(settings, pool)
        store.add(seeds())
        producer = kafka.producer()
        token = ServiceToken(settings.token_url, settings.client_id, settings.client_secret)
        investigator = Investigator(
            Tools(settings.tools_url, token),
            GatewayModel(settings.model_url, Budget.connect(settings.redis_url, settings.tokens_per_hour)),
            PostgresSaver(pool),
        )
        return Worker(part, [INCIDENTS], Incidents(investigator, store, producer),
                      kafka.consumer("opspilot-investigations"), producer, batch=AT_ONCE)  # fmt: skip
    if part == "history":
        return Worker(part, [INCIDENTS, CHANGES], open_lakehouse(settings.env).load,
                      kafka.consumer("opspilot-history"), kafka.producer(), batch=500)  # fmt: skip
    if part == "anomalies":
        store = Observations(settings.clickhouse_url)
        platform = Platform(settings.platform_url, settings.source_name, settings.source_secret)
        return Detector(store, Watch(store, AnomalyModel.load()), platform, settings.detector_seconds)
    raise SystemExit(f"There is no part called {part!r}")


def main(arguments: list[str] | None = None) -> None:
    part = (sys.argv[1:] if arguments is None else arguments)[0]
    telemetry.configure(f"opspilot-{part}")
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    try:
        build(part, Settings.read()).run(stop)
    finally:
        telemetry.shut_down()


if __name__ == "__main__":
    main()

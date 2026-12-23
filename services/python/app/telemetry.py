# Author: Animesh Kumar Dubey
"""OpenTelemetry traces, metrics and logs, exported over OTLP/HTTP only when configured.

Instruments are made through the global API, so they do nothing until ``configure`` installs the SDK,
which it does only when OTEL_EXPORTER_OTLP_ENDPOINT is set. Log lines always go to the console, and to
the collector as well when OTEL_LOGS_ENABLED is "true"; each then carries the trace it belongs to.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterator

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"
_meter = metrics.get_meter("opspilot.agents")
_providers: list = []
_gauges: dict[tuple[str, str], Callable[[], float]] = {}

messages = _meter.create_counter("opspilot_worker_messages_total", description="Messages by worker and result.")
model_calls = _meter.create_counter("opspilot_model_calls_total", description="Calls to language models.")
tool_calls = _meter.create_counter("opspilot_tool_calls_total", description="Calls to the read-only tools.")
investigations = _meter.create_counter("opspilot_investigations_total", description="Investigations by result.")
seconds = _meter.create_histogram("opspilot_investigation_seconds", unit="s", description="Time of an investigation.")


def _read(name: str) -> Callable[[CallbackOptions], Iterator[Observation]]:
    def read(_: CallbackOptions) -> Iterator[Observation]:
        for (gauge, label), value in list(_gauges.items()):
            if gauge == name:
                yield Observation(value(), {"of": label})

    return read


for _name, _about in {
    "opspilot_up": "Always 1, so that a service with nothing to do is not taken for one that stopped.",
    "opspilot_worker_idle_seconds": "Seconds since a worker last finished a round.",
    "opspilot_breaker_open": "1 while calls to another service are paused.",
}.items():
    _meter.create_observable_gauge(_name, callbacks=[_read(_name)], description=_about)


def gauge(name: str, label: str, value: Callable[[], float]) -> None:
    _gauges[name, label] = value


class Heartbeat:
    """Shows how long ago a worker last finished a round, so that a stuck one is noticed."""

    def __init__(self, worker: str) -> None:
        self.at = time.monotonic()
        gauge("opspilot_worker_idle_seconds", worker, lambda: time.monotonic() - self.at)

    def beat(self) -> None:
        self.at = time.monotonic()


def configure(service: str, app: FastAPI | None = None) -> bool:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # These write a line for every call and would bury everything else.
    for chatty in ("httpx", "httpx2", "databricks.sql"):
        logging.getLogger(chatty).setLevel(logging.WARNING)
    if not os.getenv(ENDPOINT, "").strip():
        return False
    resource = Resource.create({SERVICE_NAME: service})
    traces = TracerProvider(resource=resource)
    traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(traces)
    meters = MeterProvider(
        resource=resource,
        metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=10_000)],
    )
    metrics.set_meter_provider(meters)
    gauge("opspilot_up", service, lambda: 1.0)
    _providers.extend([traces, meters])
    if os.getenv("OTEL_LOGS_ENABLED", "").strip().lower() == "true":
        lines = LoggerProvider(resource=resource)
        lines.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
        logging.getLogger().addHandler(LoggingHandler(logger_provider=lines))
        _providers.append(lines)
    if app is not None:
        FastAPIInstrumentor.instrument_app(app, tracer_provider=traces, meter_provider=meters, excluded_urls="health")
    return True


def shut_down() -> None:
    """Sends what is still waiting before the process ends."""
    while _providers:
        _providers.pop().shutdown()

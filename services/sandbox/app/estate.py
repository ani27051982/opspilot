# Author: Animesh Kumar Dubey
"""A made-up company whose services can break and be repaired.

Nothing here is scripted per incident. Each service has a state (version, replicas, settings, traffic),
every signal is worked out from that state, and callers suffer when what they call is slow. So a fix
helps only when it changes the thing that is wrong, in the real estate and in its twin alike.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

POOL = "DB_POOL_SIZE"
RETRIES = "RETRY_LIMIT"
MEMORY_MB = 1024


@dataclass
class Service:
    name: str
    team: str
    tier: int
    language: str
    depends_on: tuple[str, ...] = ()
    rate: float = 100.0  # requests a second on an ordinary day
    latency: float = 80.0  # ms, 95th percentile
    replicas: int = 3
    usual_replicas: int = 3
    version: str = "v1.0.0"
    previous: str = "v0.9.0"
    config: dict[str, int] = field(default_factory=lambda: {POOL: 40, RETRIES: 2})
    consumer: bool = False
    traffic: float = 1.0
    outage: bool = False
    up_for: float = 3600.0
    leaked: float = 0.0
    lag: float = 0.0
    restarts: int = 0

    def facts(self) -> dict:
        return {"version": self.version, "previousVersion": self.previous, "replicas": self.replicas,
                "config": dict(self.config)}  # fmt: skip


@dataclass(frozen=True)
class Defect:
    """What is wrong with one version of a service."""

    slower: float = 1.0
    errors: float = 0.0
    line: str = ""
    leak_mb: float = 0.0  # memory lost in a second


@dataclass(frozen=True)
class Signals:
    request_rate: float
    error_rate: float
    latency_p95_ms: float
    cpu: float
    memory: float
    pool_usage: float
    queue_lag: float
    restarts: float
    replicas: float


LIMITS = {
    "error_rate": 0.03,
    "latency_p95_ms": 3.0,  # times the usual value
    "cpu": 0.9,
    "memory": 0.8,
    "pool_usage": 0.98,
    "queue_lag": 5000.0,
}


def _services() -> list[Service]:
    return [
        Service("web-edge", "platform", 1, "Go", ("checkout-api", "identity-edge", "catalog-api"), 900, 120, 6, 6,
                "v5.2.1", "v5.2.0"),
        Service("checkout-api", "payments", 1, "Java", ("payments-gateway", "inventory-api", "orders-db"), 220, 180, 4,
                4, "v2.18.3", "v2.18.2"),
        Service("payments-gateway", "payments", 1, "Java", ("ledger-stream",), 120, 210, 3, 3, "v3.4.0", "v3.3.9"),
        Service("identity-edge", "identity", 1, "Go", ("users-db",), 300, 60, 4, 4, "v1.9.7", "v1.9.6"),
        Service("catalog-api", "catalog", 2, "Python", ("search-index",), 480, 90, 4, 4, "v4.0.2", "v4.0.1"),
        Service("inventory-api", "supply", 2, "Kotlin", ("orders-db",), 160, 70, 3, 3, "v2.6.0", "v2.5.4"),
        Service("ledger-stream", "payments", 2, "Java", ("orders-db",), 240, 40, 3, 3, "v1.12.5", "v1.12.4",
                consumer=True),
        Service("notifications", "growth", 3, "Python", ("ledger-stream",), 60, 110, 2, 2, "v0.8.3", "v0.8.2"),
        Service("orders-db", "data", 1, "PostgreSQL", (), 700, 12, 2, 2, "v16.4", "v16.3"),
        Service("users-db", "data", 1, "PostgreSQL", (), 320, 9, 2, 2, "v16.4", "v16.3"),
        Service("search-index", "catalog", 2, "OpenSearch", (), 480, 35, 3, 3, "v2.17.1", "v2.17.0"),
    ]  # fmt: skip


class Estate:
    def __init__(self) -> None:
        self.services = {service.name: service for service in _services()}
        self.defects: dict[tuple[str, str], Defect] = {}

    def calm(self) -> list[tuple[str, str, str]]:
        """Everything is as it was at the start. Returns the services with another version: now and before."""
        ran = {name: service.version for name, service in self.services.items()}
        self.services = {service.name: service for service in _services()}
        self.defects = {}
        return [(name, s.version, ran[name]) for name, s in self.services.items() if s.version != ran[name]]

    def twin(self) -> Estate:
        return copy.deepcopy(self)

    def callers(self, name: str) -> list[str]:
        """Everything that calls this service, directly or through others; the nearest first."""
        found: list[str] = []
        waiting = [name]
        while waiting:
            called = waiting.pop(0)
            for service in self.services.values():
                if called in service.depends_on and service.name not in found:
                    found.append(service.name)
                    waiting.append(service.name)
        return found

    def defect(self, service: Service) -> Defect:
        return self.defects.get((service.name, service.version), Defect())

    def advance(self, seconds: float) -> None:
        for service in self.services.values():
            service.up_for += seconds
            service.leaked += self.defect(service).leak_mb * seconds
            if service.leaked >= MEMORY_MB * 0.65:  # killed for its memory, and it begins again
                service.leaked = 0.0
                service.up_for = 0.0
                service.restarts += 1
            if service.consumer:
                arriving = service.rate * service.traffic
                handled = service.rate * 1.35 * service.replicas / service.usual_replicas
                service.lag = max(service.lag + (arriving - handled) * seconds, 0.0)

    def signals(self, name: str) -> Signals:
        service = self.services[name]
        defect = self.defect(service)
        rate = service.rate * service.traffic
        cpu = 0.45 * service.traffic * service.usual_replicas / service.replicas
        slower, errors = defect.slower, defect.errors
        if cpu > 0.85:  # requests begin to wait for each other
            slower *= 1 + (cpu - 0.85) * 12
            errors += min((cpu - 0.85) * 0.25, 0.3)
        # Connections in use grow with the traffic and with how long each request holds one.
        usage = 14 * service.traffic * min(defect.slower, 2.0) / service.config[POOL]
        if usage > 1:
            slower *= 1 + usage * 2
            errors += min((usage - 1) * 0.12, 0.35)
        memory = 0.35 + service.leaked / MEMORY_MB
        if memory > 0.75:
            slower *= 1.8
        if service.up_for < 20 and service.replicas == 1:
            errors += 0.5  # nobody else answers while it starts
        if service.outage:
            slower, errors = slower * 8, errors + 0.55
        latency = service.latency * slower
        for called in service.depends_on:
            seen = self.signals(called)
            latency += max(seen.latency_p95_ms - self.services[called].latency, 0) * 0.8
            errors += max(seen.error_rate - 0.002, 0) * 0.6
        return Signals(
            request_rate=rate,
            error_rate=min(0.002 + errors, 1.0),
            latency_p95_ms=latency,
            cpu=min(cpu, 1.0),
            memory=min(memory, 1.0),
            pool_usage=min(usage, 1.0),
            queue_lag=service.lag,
            restarts=float(service.restarts),
            replicas=float(service.replicas),
        )

    def health(self, name: str) -> list[dict]:
        """Each signal against its limit."""
        now = self.signals(name)
        limits = LIMITS | {"latency_p95_ms": LIMITS["latency_p95_ms"] * self.services[name].latency}
        return [
            {"name": signal, "value": round(value, 4), "limit": limit, "ok": value <= limit}
            for signal, limit in limits.items()
            for value in [getattr(now, signal)]
        ]

    def healthy(self, name: str) -> bool:
        return all(check["ok"] for check in self.health(name))

# Author: Animesh Kumar Dubey
"""Things that go wrong in the estate. Each one changes the state, and leaves the traces it would leave."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.estate import POOL, Defect, Estate, Service


@dataclass(frozen=True)
class Change:
    """A deployment or a setting that somebody changed, as the delivery pipeline reports it."""

    service: str
    kind: str  # DEPLOY or CONFIG
    summary: str
    by: str
    version: str | None = None
    previous_version: str | None = None


def _deploy(estate: Estate, service: Service, defect: Defect, summary: str) -> Change:
    major, minor, patch = service.version.removeprefix("v").split(".")
    service.previous, service.version = service.version, f"v{major}.{minor}.{int(patch) + 1}"
    service.up_for = 0.0
    estate.defects[service.name, service.version] = defect
    return Change(service.name, "DEPLOY", summary, "delivery-pipeline", service.version, service.previous)


def bad_deploy(estate: Estate, service: Service) -> Change:
    line = "PriceCalculator: timeout after 1500 ms while rounding line items"
    return _deploy(estate, service, Defect(slower=6.0, errors=0.08, line=line), "New price rounding")


def leaking_deploy(estate: Estate, service: Service) -> Change:
    service.leaked = 0.0
    service.leak_mb = 3.0
    line = "SessionCache: 48211 entries held, none removed"
    return _deploy(estate, service, Defect(line=line), "Keep sessions in memory")


def small_pool(estate: Estate, service: Service) -> Change:
    before = service.config[POOL]
    service.config[POOL] = 8
    return Change(service.name, "CONFIG", f"{POOL} changed from {before} to 8 to save connections", "sam.okafor")


def traffic(estate: Estate, service: Service) -> None:
    service.traffic = 2.6


def slow_consumers(estate: Estate, service: Service) -> None:
    service.traffic = 1.9


def outage(estate: Estate, service: Service) -> None:
    service.outage = True


# The kind of fault, and a service where it makes sense.
FAULTS: dict[str, tuple[Callable[[Estate, Service], Change | None], str]] = {
    "BAD_DEPLOY": (bad_deploy, "checkout-api"),
    "POOL_EXHAUSTED": (small_pool, "inventory-api"),
    "MEMORY_LEAK": (leaking_deploy, "identity-edge"),
    "TRAFFIC_SPIKE": (traffic, "catalog-api"),
    "CONSUMER_LAG": (slow_consumers, "ledger-stream"),
    "DEPENDENCY_DOWN": (outage, "users-db"),
}


def start(estate: Estate, kind: str, name: str | None = None) -> Change | None:
    fault, usual = FAULTS[kind]
    return fault(estate, estate.services[name or usual])

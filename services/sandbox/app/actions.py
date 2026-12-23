# Author: Animesh Kumar Dubey
"""The four things that a command may do, and what each one may touch.

A target is where they happen: the made-up estate, or deployments in a sandbox namespace of a
Kubernetes cluster (app/kubernetes.py). Both check the command against the same list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.estate import POOL, RETRIES, Estate

ACTIONS = ("ROLLBACK", "RESTART", "SCALE", "SET_CONFIG")
SETTINGS = {POOL: (5, 200), RETRIES: (0, 5)}
MOST_REPLICAS = 20
LOOK_AHEAD_SECONDS = 360
SETTLED_AFTER_SECONDS = 90


class RefusedError(Exception):
    """The command is not on the list, or does not fit this service now."""


@dataclass(frozen=True)
class Action:
    kind: str
    service: str
    parameters: dict[str, Any]


class Target(Protocol):
    def services(self) -> list[str]: ...
    def facts(self, service: str) -> dict: ...
    def simulate(self, action: Action) -> dict: ...
    def apply(self, action: Action) -> tuple[dict, dict]: ...
    def restore(self, action: Action, before: dict) -> dict: ...
    def health(self, service: str) -> dict: ...


def check(action: Action, services: list[str]) -> None:
    given = action.parameters
    if action.kind not in ACTIONS:
        raise RefusedError(f"{action.kind} is not an allowed action")
    if action.service not in services:
        raise RefusedError(f"{action.service} is not a service of this sandbox")
    expected = {"SCALE": {"replicas"}, "SET_CONFIG": {"name", "value"}}.get(action.kind, set())
    if set(given) != expected:
        raise RefusedError(f"{action.kind} takes {', '.join(sorted(expected)) or 'no parameters'}")
    if action.kind == "SCALE" and not (_whole(given["replicas"]) and 1 <= given["replicas"] <= MOST_REPLICAS):
        raise RefusedError(f"replicas has to be between 1 and {MOST_REPLICAS}")
    if action.kind == "SET_CONFIG":
        if given["name"] not in SETTINGS:
            raise RefusedError(f"Only {' and '.join(SETTINGS)} may be changed")
        low, high = SETTINGS[given["name"]]
        if not (_whole(given["value"]) and low <= given["value"] <= high):
            raise RefusedError(f"{given['name']} has to be between {low} and {high}")


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _worst(estate: Estate, names: list[str]) -> dict[str, list[dict]]:
    """The worst of each signal once things have settled, because a leak comes and goes."""
    worst: dict[str, list[dict]] = {}
    for second in range(0, LOOK_AHEAD_SECONDS, 15):
        estate.advance(15)
        if second >= SETTLED_AFTER_SECONDS:
            for name in names:
                seen = estate.health(name)
                before = worst.get(name, seen)
                worst[name] = [max(a, b, key=lambda s: s["value"]) for a, b in zip(before, seen, strict=True)]
    return worst


def _well(signals: list[dict]) -> bool:
    return all(signal["ok"] for signal in signals)


class EstateTarget:
    def __init__(self, estate: Estate) -> None:
        self.estate = estate

    def services(self) -> list[str]:
        return list(self.estate.services)

    def facts(self, service: str) -> dict:
        return self.estate.services[service].facts()

    @staticmethod
    def _do(estate: Estate, action: Action) -> None:
        service = estate.services[action.service]
        if action.kind == "ROLLBACK":
            service.version, service.previous = service.previous, service.version
            service.up_for, service.leaked, service.leak_mb = 0.0, 0.0, 0.0
        elif action.kind == "RESTART":
            service.up_for, service.leaked = 0.0, 0.0
        elif action.kind == "SCALE":
            service.replicas = action.parameters["replicas"]
        else:
            service.config[action.parameters["name"]] = action.parameters["value"]

    def simulate(self, action: Action) -> dict:
        """Tries it on a copy of the estate, next to a second copy where nothing is done."""
        check(action, self.services())
        reach = [action.service, *self.estate.callers(action.service)]
        changed, unchanged = self.estate.twin(), self.estate.twin()
        self._do(changed, action)
        after, without = _worst(changed, reach), _worst(unchanged, reach)
        worse = [name for name in reach if _well(without[name]) and not _well(after[name])]
        own = action.service
        warnings = [f"{name} would get worse" for name in worse]
        if _well(without[own]):
            warnings.append("The service is well without it")
        if changed.services[own].leak_mb:
            warnings.append("The memory would fill up again, so this only buys time")
        if action.kind in ("ROLLBACK", "RESTART") and self.estate.services[own].replicas == 1:
            warnings.append("There is one replica, so the service would be away for a moment")
        return {
            "helps": not worse and _well(after[own]),
            "lookAheadSeconds": LOOK_AHEAD_SECONDS,
            "affected": reach[1:],
            "warnings": warnings,
            "signals": [
                {"name": then["name"], "limit": then["limit"], "without": now["value"], "with": then["value"]}
                for then, now in zip(after[own], without[own], strict=True)
            ],
        }

    def apply(self, action: Action) -> tuple[dict, dict]:
        check(action, self.services())
        before = self.facts(action.service)
        self._do(self.estate, action)
        return before, self.facts(action.service)

    def restore(self, action: Action, before: dict) -> dict:
        service = self.estate.services[action.service]
        if action.kind != "RESTART":  # nothing about a restart can be taken back
            service.version, service.previous = before["version"], before["previousVersion"]
            service.replicas, service.config = before["replicas"], dict(before["config"])
        return self.facts(action.service)

    def health(self, service: str) -> dict:
        signals = self.estate.health(service)
        return {"healthy": _well(signals), "signals": signals}

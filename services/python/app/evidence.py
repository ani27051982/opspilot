# Author: Animesh Kumar Dubey
"""Turns what the tools found into numbered facts, and says how well the facts support a cause.

Every fact is a sentence that code wrote from data, with a code that says what kind of sign it is. The
model may only argue with these facts. How sure an explanation can be is worked out here and not by the
model: it needs the signs that its cause always leaves, and signs of another cause count against it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

CAUSES = ("BAD_DEPLOY", "BAD_CONFIG", "MEMORY_LEAK", "TRAFFIC_SPIKE", "CONSUMER_LAG", "DEPENDENCY_DOWN", "UNKNOWN")
WORDS = {
    "BAD_DEPLOY": "A deployment made it worse",
    "BAD_CONFIG": "A changed setting made it worse",
    "MEMORY_LEAK": "Memory fills up until the service restarts",
    "TRAFFIC_SPIKE": "More traffic than the service can take",
    "CONSUMER_LAG": "Messages arrive faster than they are handled",
    "DEPENDENCY_DOWN": "Something that it depends on does not work",
    "UNKNOWN": "The signs fit no known cause",
}


@dataclass(frozen=True)
class Signs:
    needs: frozenset[str]
    fits: frozenset[str]
    against: frozenset[str]


SIGNS = {
    "BAD_DEPLOY": Signs(frozenset({"DEPLOYED"}), frozenset({"ERRORS_UP", "SLOWER", "LOG_ERRORS"}),
                        frozenset({"POOL_FULL", "CPU_HIGH", "MEMORY_HIGH", "TRAFFIC_UP", "STORAGE_AWAY"})),
    "BAD_CONFIG": Signs(frozenset({"CONFIG_CHANGED", "POOL_FULL"}), frozenset({"ERRORS_UP", "SLOWER", "LOG_ERRORS"}),
                        frozenset({"CPU_HIGH", "MEMORY_HIGH", "TRAFFIC_UP", "STORAGE_AWAY"})),
    "MEMORY_LEAK": Signs(frozenset({"MEMORY_HIGH"}), frozenset({"DEPLOYED", "LOG_MEMORY", "RESTARTED"}),
                         frozenset({"TRAFFIC_UP", "POOL_FULL", "CPU_HIGH", "STORAGE_AWAY"})),
    "TRAFFIC_SPIKE": Signs(frozenset({"TRAFFIC_UP", "CPU_HIGH"}), frozenset({"SLOWER", "LOG_QUEUE"}),
                           frozenset({"DEPLOYED", "CONFIG_CHANGED", "MEMORY_HIGH", "LAG_GROWING"})),
    "CONSUMER_LAG": Signs(frozenset({"LAG_GROWING"}), frozenset({"TRAFFIC_UP", "LOG_LAG"}),
                          frozenset({"DEPLOYED", "CONFIG_CHANGED", "STORAGE_AWAY"})),
    "DEPENDENCY_DOWN": Signs(frozenset({"STORAGE_AWAY"}), frozenset({"ERRORS_UP", "SLOWER", "LOG_ERRORS"}),
                             frozenset({"DEPLOYED", "CONFIG_CHANGED", "POOL_FULL", "CPU_HIGH", "MEMORY_HIGH"})),
}  # fmt: skip
COMPLAINTS = (
    ("STORAGE_AWAY", ("could not accept connection", "storage does not answer", "no such host")),
    ("POOL_FULL", ("connection is not available", "too many connections")),
    ("LOG_MEMORY", ("gc overhead", "out of memory", "outofmemory")),
    ("LOG_LAG", ("messages behind",)),
    ("LOG_QUEUE", ("queue is growing",)),
    ("CALLEE_FAILS", ("upstream timeout", "upstream connect error")),
)


@dataclass(frozen=True)
class Fact:
    id: str
    code: str
    kind: str  # signal, change, log, trace, model or dependency
    service: str
    text: str
    at: str | None = None  # when it happened, or when it was measured


class Evidence:
    """The facts of one investigation, each with a number that the agents cite."""

    def __init__(self, facts: Iterable[dict[str, Any]] = ()) -> None:
        self.facts = [Fact(**fact) for fact in facts]

    def add(self, code: str, kind: str, service: str, text: str, at: Any = None) -> None:
        text = text.replace("\0", "")  # PostgreSQL, which keeps the steps, takes no zero characters
        if any((f.code, f.kind, f.service, f.text) == (code, kind, service, text) for f in self.facts):
            return
        self.facts.append(Fact(f"E{len(self.facts) + 1}", code, kind, service, text,
                               str(at or datetime.now(UTC).isoformat())))  # fmt: skip

    def plain(self) -> list[dict[str, Any]]:
        return [asdict(fact) for fact in self.facts]

    def known(self, ids: Iterable[str]) -> list[str]:
        """The cited facts that exist. Whatever else a model cites was made up."""
        there = {fact.id for fact in self.facts}
        return [i for i in dict.fromkeys(ids) if i in there]

    def seconds_old(self, ids: Iterable[str]) -> float:
        """The age of the oldest measurement among these facts. A deployment or a log line may be older."""
        wanted, now = set(ids), datetime.now(UTC)
        measured = [f for f in self.facts if f.id in wanted and f.kind in ("signal", "trace", "model") and f.at]
        return max(((now - datetime.fromisoformat(f.at)).total_seconds() for f in measured), default=0.0)

    def codes(self, service: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for fact in self.facts:
            if fact.service == service:
                found.setdefault(fact.code, []).append(fact.id)
        return found

    def unwell(self, service: str) -> bool:
        return bool(self.codes(service).keys() & {"ERRORS_UP", "SLOWER", "MEMORY_HIGH", "LAG_GROWING", "CPU_HIGH",
                                                  "POOL_FULL"})  # fmt: skip

    def support(self, cause: str, service: str) -> tuple[float, list[str]]:
        """From 0 to 1, with the facts behind it."""
        signs = SIGNS.get(cause)
        seen = self.codes(service)
        if signs is None or not signs.needs <= seen.keys():
            return 0.0, []
        fitting = signs.fits & seen.keys()
        against = signs.against & seen.keys()
        value = 0.55 + 0.4 * len(fitting) / len(signs.fits) - 0.15 * len(against)
        cited = [i for code in (*sorted(signs.needs), *sorted(fitting)) for i in seen[code]]
        return round(min(max(value, 0.05), 0.95), 2), cited

    # What each tool found, as facts.

    def signals(self, service: str, summary: list[dict[str, Any]]) -> None:
        for line in summary:
            name, now, usual = line["name"], line["now"], line["usual"]
            before = "" if usual is None else ", usually "
            if name == "error_rate" and now > max(0.02, 3 * (usual or 0)):
                self.add("ERRORS_UP", "signal", service, f"{now:.1%} of the requests to {service} fail"
                         f"{before and f'{before}{usual:.1%}'}")  # fmt: skip
            elif name == "latency_p95_ms" and usual and now > 1.8 * usual:
                self.add("SLOWER", "signal", service, f"{service} takes {now:.0f} ms{before}{usual:.0f} ms")
            elif name == "cpu" and now > 0.85:
                self.add("CPU_HIGH", "signal", service, f"The processors of {service} are {now:.0%} busy")
            elif name == "memory" and (now > 0.75 or usual and now > usual + 0.25):
                self.add("MEMORY_HIGH", "signal", service, f"{now:.0%} of the memory of {service} is in use"
                         f"{before and f'{before}{usual:.0%}'}")  # fmt: skip
            elif name == "pool_usage" and now > 0.97:
                self.add("POOL_FULL", "signal", service, f"All database connections of {service} are in use")
            elif name == "queue_lag" and now > 2000:
                self.add("LAG_GROWING", "signal", service, f"{now:.0f} messages wait for {service}")
            elif name == "request_rate" and usual and now > 1.5 * usual:
                self.add("TRAFFIC_UP", "signal", service, f"{service} gets {now / usual:.1f} times its usual traffic")
            elif name == "replicas":
                self.add("REPLICAS", "signal", service, f"{service} runs with {now:.0f} replicas")
            elif name == "restarts" and usual is not None and line["most"] > usual:
                self.add("RESTARTED", "signal", service, f"{service} restarted {line['most'] - usual:.0f} times")

    def anomaly(self, service: str, model: str, verdict: dict[str, Any] | None) -> None:
        if verdict and verdict["score"] >= 1:
            what = ", ".join(verdict["reasons"]) or "many signals a little"
            self.add("UNUSUAL", "model", service, f"The model {model} finds {service} unusual "
                     f"({verdict['score']:.1f} times the border): {what}")  # fmt: skip

    def changes(self, changes: list[dict[str, Any]]) -> None:
        for change in changes:
            at = str(change["at"])
            # A repair from here was checked right after it ran, and undone if it did not help.
            code = "REPAIR" if change["by"].startswith("OpsPilot") else "CONFIG_CHANGED"
            if change["kind"] == "DEPLOY":
                # A version that was replaced again by the one before it does not run any more. Neither it nor
                # the way back can be the reason for what happens now.
                others = [o for o in changes if o["service"] == change["service"] and o["kind"] == "DEPLOY"]
                back = any(str(o["at"]) > at and o["version"] == change["previous_version"] for o in others)
                code = "TAKEN_BACK" if back or _way_back(change, others) else "DEPLOYED"
            clock = datetime.fromisoformat(at).strftime("%H:%M:%S")
            what = f" {change['version']} after {change['previous_version']}" if change["version"] else ""
            self.add(code, "change", change["service"],
                     f"{clock} UTC: {change['service']}{what}, by {change['by']}: {change['summary']}", at)  # fmt: skip

    def undone(self, service: str) -> bool:
        """Did a repair from here not help, so that it was taken back?"""
        return any(f.service == service and ", by OpsPilot for " in f.text and f.text.endswith(" was undone")
                   for f in self.facts if f.kind == "change")  # fmt: skip

    def complaints(self, service: str, complaints: list[dict[str, Any]]) -> None:
        for found in complaints:
            line = found["line"]
            code = next((c for c, words in COMPLAINTS if any(w in line.lower() for w in words)), "LOG_ERRORS")
            if code == "LOG_ERRORS" and found["level"] != "ERROR":
                code = "LOG_WARNS"
            self.add(code, "log", service, f"{found['times']} times in the log of {service}: “{line[:300]}”",
                     found["first"])  # fmt: skip

    def calls(self, service: str, calls: list[dict[str, Any]]) -> None:
        for call in calls:
            if call["failing"] >= 0.1:
                self.add("CALLEE_FAILS", "trace", service,
                         f"{call['failing']:.0%} of the calls from {service} to {call['service']} fail")  # fmt: skip

    def impact(self, service: str, impact: list[dict[str, Any]]) -> None:
        if impact:
            names = ", ".join(line["service"] for line in impact[:6])
            self.add("IMPACT", "dependency", service, f"{len(impact)} services depend on {service}: {names}")


def _way_back(change: dict[str, Any], deployments: list[dict[str, Any]]) -> bool:
    """Returns to what ran before an earlier version. The same version once more after that is new again."""
    earlier = [
        d for d in deployments if str(d["at"]) < str(change["at"]) and d["previous_version"] == change["version"]
    ]
    return any(not _way_back(d, deployments) for d in earlier)

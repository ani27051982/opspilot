#!/usr/bin/env python3
# Author: Animesh Kumar Dubey
"""Failure tests on the running platform: break one thing, watch what people and operators get.

Start the platform with docker-compose.yml, docker-compose.test.yml and docker-compose.faults.yml.
After every failure the same must be true: no alert that was taken is lost, nothing changed without the
policy, a simulation and an approval, no command ran twice, and the right alert reached the operators.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "e2e"))
from platform_client import (
    ESTATE,
    Answer,
    Person,
    advised,
    call,
    check,
    compose,
    detail,
    quiet_estate,
    sandbox,
    sql,
    stamp,
    status_of,
    wait_for,
)

RUN = f"fault-{int(time.time())}"
# None of these calls another one, so an alert about each opens an incident of its own.
APART = ("payments-gateway", "inventory-api", "search-index", "notifications", "users-db")

ravi, mona, theo = Person("ravi"), Person("mona"), Person("theo")


@contextmanager
def cut(name: str) -> Iterator[None]:
    """The connection from the API to one other service is cut until the block ends."""
    proxy(name, False)
    print(f"-- the way to {name} is cut", flush=True)
    try:
        yield
    finally:
        proxy(name, True)
        print(f"-- {name} is back", flush=True)


def proxy(name: str, enabled: bool) -> None:
    # Toxiproxy refuses callers that look like a browser.
    headers = {"User-Agent": "opspilot-fault-tests"}
    body = json.dumps({"enabled": enabled}).encode()
    request = urllib.request.Request(f"http://localhost:8474/proxies/{name}", body, headers, method="POST")
    urllib.request.urlopen(request, timeout=10).close()


@contextmanager
def stopped(service: str) -> Iterator[None]:
    compose("stop", service)
    print(f"-- {service} is stopped", flush=True)
    try:
        yield
    finally:
        compose("start", service)
        print(f"-- {service} is started again", flush=True)


def alerts() -> list[dict]:
    return call("GET", "http://localhost:9093/api/v2/alerts?active=true").body


def is_open(alert: dict, name: str, job: str | None) -> bool:
    labels = alert["labels"]
    return labels["alertname"] == name and labels.get("job") == job


def expect_alert(name: str, since: float, job: str | None = None, seconds: float = 200) -> None:
    """The alert started after ``since``, and the operators got a mail about it after that."""

    def after(moment: str) -> bool:
        return datetime.fromisoformat(moment).timestamp() >= since

    def mailed() -> bool:
        started = [a for a in alerts() if is_open(a, name, job) and after(a["startsAt"])]
        box = call("GET", "http://localhost:8025/api/v1/messages?limit=500").body["messages"]
        news = [mail for mail in box if name in mail["Subject"] and "FIRING" in mail["Subject"]]
        return bool(started and news) and after(news[0]["Created"])

    wait_for(mailed, f"alert {name} was mailed", seconds, 2)


def incident(service: str, name: str) -> str:
    taken = ESTATE.alert(service, f"{name}-{RUN}")
    check(taken.status == 202, f"an alert of {service} was taken ({taken.status})", quiet=True)
    return taken["incidentId"]


def one_more(service: str, about: str) -> str:
    """Asks for one more replica, which the simulation always finds harmless and good."""
    wish = {"service": service, "action": "SCALE", "parameters": {"replicas": replicas(service) + 1}, "risk": "LOW",
            "reason": "One more for the failure tests"}  # fmt: skip
    asked = ravi.post(f"/incidents/{about}/changes", wish)
    check(asked.status == 202, f"a change of {service} was asked for ({asked.text[:150]})", quiet=True)
    return asked["id"]


def replicas(service: str) -> int:
    return sandbox("/estate")[service]["replicas"]


def change(identity: str) -> dict:
    return ravi.get(f"/changes/{identity}").body


def ended(identity: str, status: str, message: str, seconds: float = 180) -> dict:
    found = wait_for(lambda: (now := change(identity)).get("finishedAt") and now, message, seconds)
    check(found["status"] == status, f"it ended as {found['status'].lower().replace('_', ' ')}: {found['detail']}")
    return found


def waiting(service: str, name: str) -> str:
    """A change that has been simulated and waits for people."""
    identity = one_more(service, incident(service, name))
    wait_for(lambda: change(identity)["status"] == "WAITING_APPROVAL", "a change waits for an approval", 60)
    return identity


def approve(identity: str) -> None:
    for person in (mona, theo)[: change(identity)["approvalsNeeded"]]:
        said = person.post(f"/changes/{identity}/approvals", {"decision": "APPROVE", "note": None})
        check(said.status < 300, f"{person.name} approved it ({said.text[:150]})", quiet=True)


def model_away() -> None:
    """Without a language model the agents cannot think, so people get the incidents at once."""
    before = advised(ravi, incident("ledger-stream", "WithModel"), needs="NEEDS_PERSON")["investigations"][0]
    check(before["result"], "and they answer")
    quiet_estate(ravi)
    since = time.time()
    with stopped("ai-gateway"):
        found = [incident(service, "NoModel") for service in APART[:4]]
        handed = lambda: all(status_of(ravi, i) == "NEEDS_PERSON" for i in found)  # noqa: E731
        wait_for(handed, "four incidents went to people", 200, 2)
        begun = time.time()
        later = incident(APART[4], "NoModel")
        check(status_of(ravi, later) == "NEEDS_PERSON" and time.time() - begun < 5, "the next one went there at once")
        told = " ".join(line["text"] for line in detail(ravi, later)["timeline"])
        check("agents do not answer" in told, "and its timeline says why")
        expect_alert("AgentBreakerOpen", since)
        expect_alert("ModelBreakerOpen", since)
    wait_for(lambda: looked_again(later), "a person sent the agents again, and they answered", 240, 5)


def looked_again(about: str) -> bool:
    """The breaker of a model may still rest when a person asks for the first time, so they ask once more."""
    if ravi.post(f"/incidents/{about}/investigations").status >= 300:
        return False
    newest = lambda: detail(ravi, about)["investigations"][0]  # noqa: E731
    wait_for(lambda: newest()["status"] != "RUNNING", "the agents finished", 180, 1, True)
    return newest()["status"] in ("DONE", "NEEDS_PERSON")


def api_killed() -> None:
    """A change that waits is a row in the database, so a restart does not lose or repeat it."""
    identity, before = waiting("payments-gateway", "Killed"), replicas("payments-gateway")
    since = time.time()
    compose("kill", "-s", "KILL", "opspilot-api")
    print("-- the API is killed while a change waits", flush=True)
    try:
        # A sender repeats an alert with the same key until somebody takes it.
        body, key = {"startedAt": stamp()}, f"away-{RUN}"
        away = ESTATE.alert("search-index", f"Away-{RUN}", key, **body)
        check(away.status in (502, 503, 504), f"alerts are told to come again ({away.status})")
        expect_alert("ServiceDown", since, "opspilot-api")
    finally:
        compose("start", "opspilot-api")
        print("-- the API is started again", flush=True)
    wait_for(lambda: ravi.get("/overview").status == 200, "the API answers", 120)
    check(ESTATE.alert("search-index", f"Away-{RUN}", key, **body).status == 202, "the alert is taken on another try")
    check(change(identity)["status"] == "WAITING_APPROVAL", "the change still waits")
    approve(identity)
    ended(identity, "VERIFIED", "it was carried out after the approval")
    check(replicas("payments-gateway") == before + 1, "once")


def answer_lost() -> None:
    """The sandbox does what it is told, but the answer never comes. Nobody guesses: it is taken back."""
    identity, before = waiting("inventory-api", "Lost"), replicas("inventory-api")
    since = time.time()
    sandbox("/misbehaviour", {"lose_answers": 1})
    approve(identity)
    ended(identity, "UNDONE", "the answer to the command was lost")
    check(replicas("inventory-api") == before, "the service is as it was before")
    expect_alert("ChangeRolledBack", since)


def undo_fails() -> None:
    """The worst case: nobody knows what the service looks like. Then a person has to look, and is told so."""
    identity, before = waiting("notifications", "Stuck"), replicas("notifications")
    since = time.time()
    sandbox("/misbehaviour", {"lose_answers": 1, "fail_undos": 3})
    approve(identity)
    found = ended(identity, "NEEDS_PERSON", "the answer was lost, and three tries to undo it failed")
    check(status_of(ravi, found["incidentId"]) == "NEEDS_PERSON", "the incident waits for a person")
    expect_alert("UndoFailed", since)
    check(replicas("notifications") == before + 1, "the command ran once and was not taken back, as the alert says")


def policy_away() -> None:
    """No answer from the policy counts as a no, before the simulation and again before the command."""
    identity, before = waiting("search-index", "NoPolicy"), replicas("search-index")
    others = {service: incident(service, "NoPolicy") for service in ("users-db", "payments-gateway")}
    since = time.time()
    with stopped("policy"):
        approve(identity)
        ended(identity, "DENIED", "an approved change was stopped")
        for refused in [one_more(service, about) for service, about in others.items()]:
            ended(refused, "DENIED", "and a new one was refused")
        expect_alert("PolicyBreakerOpen", since)
    check(replicas("search-index") == before, "nothing was changed")
    allowed = one_more("users-db", others["users-db"])
    seen = lambda: change(allowed)["status"]  # noqa: E731
    wait_for(lambda: seen() in ("WAITING_APPROVAL", "DENIED"), "a new change was decided", 90)
    if seen() == "DENIED":  # The breaker looks again after a rest.
        time.sleep(15)
        allowed = one_more("users-db", others["users-db"])
    wait_for(lambda: seen() == "WAITING_APPROVAL", "and is allowed when the policy answers again", 60)


def sandbox_cut() -> None:
    """Without a simulation nothing gets as far as an approval."""
    about = {service: incident(service, "NoSandbox") for service in APART[:2]}
    since = time.time()
    with cut("sandbox"):
        for identity in [one_more(service, found) for service, found in about.items()]:
            ended(identity, "SIMULATION_FAILED", "a change could not be tried")
        expect_alert("SandboxBreakerOpen", since)
        check(ravi.get("/overview").status == 200, "people work on")
    time.sleep(30)  # the rest of the breaker
    again = one_more(APART[0], about[APART[0]])
    wait_for(lambda: change(again)["status"] == "WAITING_APPROVAL", "asked again, it gets its simulation", 60)


def kafka_cut() -> None:
    """Kafka carries work to the agents. Alerts are taken without it, and the work goes out later."""
    since = time.time()
    with cut("kafka"):
        found = incident("users-db", "NoKafka")
        check(status_of(ravi, found) == "INVESTIGATING", "alerts are taken and open incidents")
        check(ravi.post(f"/incidents/{found}/notes", {"text": "Kafka is away"}).status == 201, "people write notes")
        expect_alert("OutboxNotDraining", since)
    left = "SELECT count(*) FROM outbox_event WHERE status = 'PENDING'"
    wait_for(lambda: int(sql(left)) < 20, "all that waited went out", 120)
    if status_of(ravi, found) == "NEEDS_PERSON" and not detail(ravi, found)["investigations"][0]["result"]:
        print("   the deadline of the agents had passed, so a person sends them again", flush=True)
        again = lambda: ravi.post(f"/incidents/{found}/investigations").status < 300  # noqa: E731
        wait_for(again, "they are sent again", 60, 3)
    check(advised(ravi, found, needs="NEEDS_PERSON")["investigations"][0]["result"], "and the agents answered")


def redis_away() -> None:
    """Redis counts requests and remembers repeats. Without it all of them pass, and the database finds repeats."""
    since = time.time()
    body, key = {"startedAt": stamp()}, f"no-redis-{RUN}"
    with stopped("redis"):
        check(ravi.get("/overview").status == 200, "requests pass without being counted")
        first, second = (ESTATE.alert("search-index", f"NoRedis-{RUN}", key, **body) for _ in range(2))
        check(first.status == second.status == 202, f"alerts are taken ({first.status}, {second.status})")
        check(first["incidentId"] == second["incidentId"] and second["repeated"], "and a repeat is still found")
        expect_alert("RateLimitsOff", since)
    wait_for(lambda: ravi.get("/overview").headers.get("x-ratelimit-remaining"), "requests are counted again", 60)


def database_away() -> None:
    """The one thing that everything needs. Nobody is told that an alert was taken when it was not."""
    same = {"startedAt": stamp()}  # a repeat has to be the same in everything

    def send() -> list[Answer]:
        return [ESTATE.alert("ledger-stream", f"Dark{n}-{RUN}", f"dark-{n}-{RUN}", **same) for n in range(3)]

    with stopped("postgres"):
        codes = sorted({answer.status for answer in send()})
        check(all(code >= 500 for code in codes), f"no alert is confirmed ({codes})")
    taken = lambda: all(answer.status == 202 for answer in send())  # noqa: E731
    wait_for(taken, "the same alerts are taken on another try", 90)
    check(sql(f"SELECT count(*) FROM alert WHERE name LIKE 'Dark_-{RUN}'") == "3", "each of them once")
    check(sql(f"SELECT count(DISTINCT incident_id) FROM alert WHERE name LIKE 'Dark_-{RUN}'") == "1", "in one incident")


# What to break, and the alerts that must not be open before, because they would not be mailed again.
SCENARIOS = {
    "model": (model_away, ("AgentBreakerOpen", "ModelBreakerOpen"), None),
    "api": (api_killed, ("ServiceDown",), "opspilot-api"),
    "answer": (answer_lost, ("ChangeRolledBack",), None),
    "undo": (undo_fails, ("UndoFailed",), None),
    "policy": (policy_away, ("PolicyBreakerOpen",), None),
    "sandbox": (sandbox_cut, ("SandboxBreakerOpen",), None),
    "kafka": (kafka_cut, ("OutboxNotDraining",), None),
    "redis": (redis_away, ("RateLimitsOff",), None),
    "database": (database_away, (), None),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=list(SCENARIOS), nargs="*")
    known = lambda: len(ravi.get("/services").body) == 11  # noqa: E731
    wait_for(known, "the services of the sandbox are registered", 90)
    for name in parser.parse_args().only or SCENARIOS:
        scenario, names, job = SCENARIOS[name]
        print(f"\n== {name}", flush=True)
        quiet = lambda: not any(is_open(a, n, job) for a in alerts() for n in names)  # noqa: E731, B023
        wait_for(quiet, "none of its alerts is open", 700, 3, True)
        sandbox("/misbehaviour", {})
        quiet_estate(ravi)
        scenario()
    quiet_estate(ravi)
    print("\nAll failure tests passed.")


if __name__ == "__main__":
    main()

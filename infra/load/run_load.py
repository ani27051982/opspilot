#!/usr/bin/env python3
# Author: Animesh Kumar Dubey
"""Load test on the running platform: an alert storm with fifty people at work, then many changes at once.

Start the platform with the test ports and LIMIT_SOURCE_RATE=600 LIMIT_SOURCE_BURST=1200, because the
storm is more than one source may send, and LIMIT_USER_RATE=200 LIMIT_USER_BURST=400, because fifty
people share six accounts here. TOKENS_PER_TENANT_HOUR=5000000 lets the agents look at all incidents of the
storm and not only at the first ones. Afterwards the database must show one incident for each fault, and the
sandbox one command for each approved change. WARMUP, NORMAL and PEAK set the length of the stages.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "e2e"))
from platform_client import ESTATE, Person, browser_sign_in, check, metric, quiet_estate, sandbox, sql, wait_for

RUN = f"load-{int(time.time())}"
FAULTS = 40
# Services of the sandbox that get a change at the same moment.
# None of them calls another one, so each alert opens an incident of its own.
CHANGES = ("payments-gateway", "inventory-api", "search-index", "notifications", "users-db")


def storm_and_people(results: Path) -> None:
    names = ["ravi", "mona", "theo", "ada", "iris", "vera"]
    signed_in = [{"refresh": browser_sign_in(name)["refresh_token"]} for name in names]
    (results / "people.json").write_text(json.dumps(signed_in))
    (results / "people.json").chmod(0o644)
    k6 = subprocess.run(
        ["docker", "run", "--rm", "--network", "host", "-e", "WARMUP", "-e", "NORMAL", "-e", "PEAK",
         "-e", f"RUN={RUN}", "-e", f"FAULTS={FAULTS}", "-v", f"{Path(__file__).parent}:/load:ro",
         "-v", f"{results}:/results", "grafana/k6:2.4.0", "run", "--quiet", "/load/alerts.js"]
    )  # fmt: skip
    sent = json.loads((results / "summary.json").read_text())["sent"]
    ours = f"WHERE service LIKE '{RUN}-%'"
    alerts, kinds = sql(f"SELECT count(*), count(DISTINCT (service, name)) FROM alert {ours}").split("|")
    check(alerts == kinds == str(FAULTS * 5), f"{sent} messages told of {alerts} alerts")
    check(sql(f"SELECT count(*) FROM incident {ours}") == str(FAULTS), f"and opened {FAULTS} incidents, one a fault")
    looked = f"SELECT count(*) FROM incident {ours} AND status <> 'INVESTIGATING'"
    wait_for(lambda: sql(looked) == str(FAULTS), "the agents looked at each of them, or a person was asked", 400, 3)
    print("   " + sql(f"SELECT string_agg(s, ', ') FROM (SELECT r.status || ' ' || count(*) AS s FROM investigation r "
                      f"JOIN incident i ON i.id = r.incident_id {ours} GROUP BY r.status) AS x"))  # fmt: skip
    waiting = "SELECT count(*) FROM outbox_event WHERE status = 'PENDING'"
    wait_for(lambda: int(sql(waiting)) < 20, "the outbox is empty", 120)
    reading = 'sum(rate(opspilot_worker_messages_total{worker="telemetry", result="done"}[1m])) > 0'
    wait_for(lambda: metric(reading), "and the workers kept reading", 60)
    check(k6.returncode == 0, "the answers came in time")


def many_changes() -> None:
    ravi, mona, theo = Person("ravi"), Person("mona"), Person("theo")
    for person in (ravi, mona, theo):
        check(person.token, f"{person.name} is signed in", quiet=True)
    quiet_estate(ravi)
    before = {name: sandbox("/estate")[name]["replicas"] for name in CHANGES}

    def one(service: str) -> str:
        incident = ESTATE.alert(service, f"LoadTest-{RUN}")["incidentId"]
        wish = {"service": service, "action": "SCALE", "parameters": {"replicas": before[service] + 1}, "risk": "LOW"}
        asked = ravi.post(f"/incidents/{incident}/changes", wish | {"reason": "One more for the load test"})
        check(asked.status == 202, f"{service}: a change was asked for ({asked.status} {asked.text[:150]})", quiet=True)
        return asked["id"]

    with ThreadPoolExecutor(8) as pool:
        ids = list(pool.map(one, CHANGES))
        states = f"SELECT string_agg(DISTINCT status, ',') FROM change WHERE id IN ({', '.join(map(repr, ids))})"
        wait_for(lambda: sql(states) == "WAITING_APPROVAL", f"all {len(ids)} were simulated and wait", 120)
        list(pool.map(lambda change: approve(change, mona, theo), ids))
    wait_for(lambda: sql(states) == "VERIFIED", "all of them ran and were checked", 180, 2)
    after = {name: sandbox("/estate")[name]["replicas"] for name in CHANGES}
    check(all(after[name] == before[name] + 1 for name in CHANGES), "each service got one more replica, and only one")


def approve(change: str, *people: Person) -> None:
    for person in people:
        if person.get(f"/changes/{change}")["status"] == "WAITING_APPROVAL":
            person.post(f"/changes/{change}/approvals", {"decision": "APPROVE", "note": None})


def main() -> None:
    for name, usual in (("WARMUP", "30s"), ("NORMAL", "3m"), ("PEAK", "1m")):
        os.environ.setdefault(name, usual)
    only = sys.argv[1:] or ["storm", "changes"]
    if "storm" in only:
        with tempfile.TemporaryDirectory() as folder:
            results = Path(folder)
            results.chmod(0o777)
            storm_and_people(results)
    if "changes" in only:
        many_changes()
    print("\nLoad test passed.")


if __name__ == "__main__":
    main()

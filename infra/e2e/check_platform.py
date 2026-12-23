#!/usr/bin/env python3
# Author: Animesh Kumar Dubey
"""End-to-end check of the running platform: from a fault in the sandbox to its repair, and to the report.

Start it first with the test ports: docker compose -f docker-compose.yml -f docker-compose.test.yml
up -d --build --wait. The check signs in like the console, breaks services in the sandbox, lets the
agents find the cause, takes changes through the policy, a simulation and a second person, and then
looks for the same requests in the traces, metrics and logs. It can be repeated on the same platform.
"""

from __future__ import annotations

import csv
import io
import json
import secrets
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from platform_client import (
    ESTATE,
    KEYCLOAK,
    ROOT,
    Person,
    Source,
    advised,
    call,
    check,
    claims,
    compose,
    detail,
    incident_of,
    metric,
    open_incidents,
    quiet_estate,
    sandbox,
    sign_in,
    sql,
    status_of,
    wait_for,
)

RUN = secrets.token_hex(4)
ravi, mona, theo, ada, iris, vera = (Person(n) for n in ("ravi", "mona", "theo", "ada", "iris", "vera"))
bela = Person("bela")


def the_front_door() -> None:
    page = call("GET", "/")
    check(page.status == 200 and '<div id="root">' in page.text, "the gateway serves the console")
    policy = page.headers.get("content-security-policy", "")
    check(KEYCLOAK in policy and "default-src 'self'" in policy, "with a content security policy")
    check(f'oidcUrl: "{KEYCLOAK}"' in call("GET", "/config.js").text, "and the address of the sign-in service")
    check(call("GET", "/api/v1/incidents").status == 401, "the API asks for a sign-in")
    check(call("GET", "/api/v1/incidents", ravi.token[:-8] + "AAAAAAAA").status == 401, "and refuses a forged token")
    check(call("GET", "/actuator/health").text == page.text, "health is not on the public address")


def who_may_what() -> None:
    for person, tenant, role in ((ravi, "northwind", "responder"), (bela, "southwind", "approver")):
        told = claims(person.token)
        right = told["tenant"] == tenant and role in told["realm_access"]["roles"]
        check(right and "opspilot-api" in told["aud"], f"{person.name} signed in for {tenant} as {role}")
    check(vera.get("/overview").status == 200, "a viewer can look")
    freeze = {"frozen": True, "reason": "I should not be able to"}
    check(vera.put("/freeze", freeze).status == 403, "but cannot stop changes")
    check(ravi.get("/audit").status == 403, "only an auditor reads the audit trail")
    check(ravi.put("/services/web-edge", {"team": "x", "tier": 1, "dependsOn": []}).status == 403, "no editing either")
    known = lambda: len(ravi.get("/services").body) == 11  # noqa: E731
    wait_for(known, "the services of the sandbox are registered", 90)
    check(bela.get("/services").body == [], "and the other company does not see them")
    agents = compose("exec", "-T", "opspilot-api", "bash", "-c", raw_get("agent-service", 8000, "/v1/map", ravi.token))
    tools = compose("exec", "-T", "opspilot-api", "bash", "-c", raw_get("tools", 8000, "/mcp", ravi.token))
    check(" 401 " in agents and " 401 " in tools, "the agent service and the tools take no token of a person")
    writes = "INSERT INTO opspilot.log (tenant) VALUES ('x')"
    reader = "clickhouse-client -u reader --password reader-local-only -q"
    refused = compose("exec", "-T", "clickhouse", "bash", "-c", f'{reader} "{writes}" 2>&1 || true')
    check("Not enough privileges" in refused or "readonly" in refused, "and what the agents read with cannot write")


def raw_get(host: str, port: int, path: str, token: str) -> str:
    ask = (
        f"GET {path} HTTP/1.0\\r\\nHost: {host}\\r\\nX-Tenant: northwind\\r\\nAuthorization: Bearer {token}\\r\\n\\r\\n"
    )
    return f"exec 3<>/dev/tcp/{host}/{port} && printf '{ask}' >&3 && head -1 <&3"


def signed_and_once() -> None:
    body = {"service": "search-index", "name": f"DiskFull-{RUN}", "severity": "WARNING", "status": "FIRING",
            "summary": "96% used, password=hunter2", "startedAt": "2026-01-01T00:00:00Z"}  # fmt: skip
    check(call("POST", "/api/v1/alerts", ravi.token, body).status == 401, "a person cannot send alerts")
    check(Source("estate", "wrong").send("/alerts", body).status == 401, "a wrong signature is refused")
    check(ESTATE.send("/alerts", body, at=int(time.time()) - 900).status == 401, "and so is an old one")
    behind = "http://localhost:8080"  # past the gateway
    check(Source("estate", "wrong").send("/alerts", body, url=behind).status == 401, "the API checks it again itself")
    key = f"alert-{RUN}"
    with ThreadPoolExecutor(50) as pool:
        answers = list(pool.map(lambda _: ESTATE.send("/alerts", body, key), range(50)))
    codes = sorted({a.status for a in answers})
    ids = {a["incidentId"] for a in answers}
    check(codes == [202] and len(ids) == 1, f"the same alert 50 times at once is one incident ({codes})")
    check(sum(not a["repeated"] for a in answers) == 1, "and only one answer calls it new")
    check(ESTATE.send("/alerts", body | {"summary": "x"}, key).status == 409, "its key fits no other alert")
    for n in range(20):
        ESTATE.send("/alerts", body, f"{key}-{n}")
    incident = ids.pop()
    found = detail(ravi, incident)
    check(found["incident"]["alerts"] == 1, "20 more reports of it changed nothing")
    check(bela.get(f"/incidents/{incident}").status == 404, "the other company cannot see it")
    ravi.post(f"/incidents/{incident}/closing", {"outcome": "FALSE_ALARM", "note": "Sent by the end-to-end check"})
    check(status_of(ravi, incident) == "CLOSED", "a person closed it as a false alarm")


def from_fault_to_repair() -> None:
    quiet_estate(ravi)
    sandbox("/faults", {"kind": "BAD_DEPLOY"})
    incident = incident_of(ravi)
    found = advised(ravi, incident["id"])
    result = found["investigations"][0]["result"]
    check(result["rootService"] == "checkout-api" and result["rootCause"] == "BAD_DEPLOY", "they found the cause")
    check(result["confidence"] >= 0.7 and all(c["passed"] for c in result["checks"]), "with enough evidence")
    known = {fact["id"] for fact in result["evidence"]}
    cited = [i for h in result["hypotheses"] for i in h["evidence"]] + result["proposal"]["evidence"]
    check(cited and set(cited) <= known, "and every claim names facts that exist")
    check(len({a["service"] for a in found["alerts"]}) >= 2, "alerts of several services are one incident")
    check(len(open_incidents(ravi)) == 1, "and there is no other one")

    wish = {k: result["proposal"][k] for k in ("action", "service", "parameters", "risk", "reason")}
    path = f"/incidents/{incident['id']}/changes"
    check(mona.post(path, wish).status == 403, "an approver cannot ask for a change")
    asked = ravi.post(path, wish)
    check(asked.status in (201, 202), f"ravi asked for what the agents advise ({asked.status})")
    check(ravi.post(path, wish).status == 409, "a second change of the same service has to wait")
    change = asked["id"]
    ready = wait_for(lambda: at(change, "WAITING_APPROVAL"), "the policy and the simulation agreed", 60)
    check(ready["simulation"]["helps"] and ready["byAgents"], "the simulation says that it helps")
    answer = {"decision": "APPROVE", "note": "I looked at the evidence"}
    check(ravi.post(f"/changes/{change}/approvals", answer).status == 403, "ravi cannot approve it")
    check(vera.post(f"/changes/{change}/approvals", answer).status == 403, "and neither can a viewer")
    check(bela.post(f"/changes/{change}/approvals", answer).status == 404, "or an approver of another company")
    check(sandbox("/estate")["checkout-api"]["version"] == "v2.18.4", "until then nothing has changed")
    check(mona.post(f"/changes/{change}/approvals", answer).status < 300, "mona approved it")
    done = wait_for(lambda: ended(change), "the change ran and was checked", 120)
    check(done["status"] == "VERIFIED" and done["health"]["healthy"], f"and it helped ({done['detail']})")
    check(sandbox("/estate")["checkout-api"]["version"] == "v2.18.3", "the old version runs again")
    wait_for(lambda: status_of(ravi, incident["id"]) == "CLOSED", "the incident closed when all stayed quiet", 480, 3)
    last = detail(ravi, incident["id"])["incident"]
    check(last["outcome"] in ("FIXED", "RECOVERED"), f"as {last['outcome'].lower()}")


def at(change: str, *status: str) -> dict | None:
    found = ravi.get(f"/changes/{change}").body
    if found["finishedAt"] and found["status"] not in status:
        check(False, f"the change ended as {found['status']}: {found['detail']}")
    return found if found["status"] in status else None


def ended(change: str) -> dict | None:
    found = ravi.get(f"/changes/{change}").body
    return found if found["finishedAt"] else None


def what_the_guards_stop() -> None:
    quiet_estate(ravi)
    sandbox("/faults", {"kind": "POOL_EXHAUSTED"})
    incident = incident_of(ravi)["id"]
    found = advised(ravi, incident)["investigations"][0]["result"]
    check(found["proposal"]["action"] == "SET_CONFIG", "the agents advise the old setting, not a rollback")
    path, base = f"/incidents/{incident}/changes", {"service": "inventory-api", "risk": "LOW"}

    def ends_as(status: str, message: str, person: Person = ravi, **wish: object) -> dict:
        asked = person.post(path, base | {"parameters": {}, "reason": f"Tried by the check: {message}"} | wish)
        check(asked.status in (201, 202), f"somebody asked ({asked.status} {asked.text[:150]})", quiet=True)
        done = wait_for(lambda: ended(asked["id"]), message, 60, quiet=True)
        check(done["status"] == status, f"{message}: {done['detail']}")
        return done

    ends_as("SIMULATION_FAILED", "a restart does not help in the simulation, so it never runs", action="RESTART")
    ends_as("DENIED", "the policy refuses a pool that is too large", action="SET_CONFIG",
            parameters={"name": "DB_POOL_SIZE", "value": 900})  # fmt: skip
    check(
        ravi.put("/freeze", {"frozen": True, "reason": "The check stops all changes"}).status < 300, "ravi stopped all"
    )
    ends_as("DENIED", "nothing is allowed while changes are stopped", action="SET_CONFIG",
            parameters={"name": "DB_POOL_SIZE", "value": 40})  # fmt: skip
    again = {"frozen": False, "reason": "The check goes on"}
    check(ravi.put("/freeze", again).status == 403, "ravi cannot allow them again")
    check(ada.put("/freeze", again).status < 300, "a platform admin can")

    proposal = found["proposal"]
    wish = {k: proposal[k] for k in ("action", "service", "parameters", "risk", "reason")}
    change = theo.post(path, wish)["id"]
    wait_for(lambda: at(change, "WAITING_APPROVAL"), "the advised change waits for an approval", 60)
    own = theo.post(f"/changes/{change}/approvals", {"decision": "APPROVE", "note": None})
    check(own.status == 403, "theo may approve, but not an own request")
    check(
        mona.post(f"/changes/{change}/approvals", {"decision": "REJECT", "note": "Not yet"}).status < 300,
        "mona said no",
    )
    check(wait_for(lambda: ended(change), "", 30, quiet=True)["status"] == "REJECTED", "so it never ran")
    change = ravi.post(path, wish)["id"]
    wait_for(lambda: at(change, "WAITING_APPROVAL"), "asked again", 60)
    mona.post(f"/changes/{change}/approvals", {"decision": "APPROVE", "note": None})
    check(wait_for(lambda: ended(change), "", 120, quiet=True)["status"] == "VERIFIED", "this time it ran and helped")


def a_change_that_does_not_help_is_undone() -> None:
    quiet_estate(ravi)
    sandbox("/faults", {"kind": "TRAFFIC_SPIKE"})
    incident = incident_of(ravi)["id"]
    proposal = advised(ravi, incident)["investigations"][0]["result"]["proposal"]
    check(proposal["action"] == "SCALE", "the agents advise more replicas")
    before = sandbox("/estate")[proposal["service"]]["replicas"]
    wish = {k: proposal[k] for k in ("action", "service", "parameters", "risk", "reason")}
    change = ravi.post(f"/incidents/{incident}/changes", wish)["id"]
    ready = wait_for(lambda: at(change, "WAITING_APPROVAL"), "the change waits for an approval", 60)
    # Something else goes wrong after the simulation, so the service is not well afterwards.
    sandbox("/faults", {"kind": "BAD_DEPLOY", "service": proposal["service"]})
    for approver in (mona, theo)[: ready["approvalsNeeded"]]:
        approver.post(f"/changes/{change}/approvals", {"decision": "APPROVE", "note": None})
    done = wait_for(lambda: ended(change), "it ran, and the service was not well", 180)
    check(done["status"] == "UNDONE", f"so it was undone: {done['detail']}")
    check(sandbox("/estate")[proposal["service"]]["replicas"] == before, "the replicas are as before")
    # After a repair that did not help, the next step is for a person to judge.
    ravi.post(f"/incidents/{incident}/investigations")
    again = advised(ravi, incident, needs="NEEDS_PERSON")["investigations"][0]["result"]
    check(again["rootCause"] != "BAD_CONFIG" and not again["proposal"], "and do not blame the repair, or guess")


def people_work_on_it() -> None:
    quiet_estate(ravi)
    taken = ESTATE.alert("notifications", f"Odd-{RUN}")
    incident = taken["incidentId"]
    check(theo.post(f"/incidents/{incident}/assignment").status < 300, "theo took an incident")
    check(
        theo.post(f"/incidents/{incident}/notes", {"text": f"Looked at the queue {RUN}"}).status == 201,
        "and wrote a note",
    )
    check(theo.post(f"/incidents/{incident}/severity", {"severity": "SEV2"}).status < 300, "and called it worse")
    found = detail(ravi, incident)
    texts = " ".join(line["text"] for line in found["timeline"])
    check(found["incident"]["assignee"] == "theo" and found["incident"]["severity"] == "SEV2", "everybody sees it")
    check(RUN in texts, "with its history")
    closing = {"outcome": "FALSE_ALARM", "note": "The queue was moved on purpose"}
    check(theo.post(f"/incidents/{incident}/closing", closing).status < 300, "theo closed it")
    check(theo.post(f"/incidents/{incident}/closing", closing).status == 409, "once")


def what_the_services_say() -> None:
    seen = ravi.get("/services/checkout-api/evidence?minutes=60").body
    names = {signal["name"] for signal in seen["signals"]}
    check({"error_rate", "latency_p95_ms", "cpu"} <= names, "the evidence explorer has the signals")
    check(any(c["kind"] == "DEPLOY" for c in seen["changes"]), "and the deployment")
    check(seen["complaints"] and seen["calls"], "and complaints and calls to others")
    lines = ravi.get("/logs?text=timeout&minutes=60")["lines"]
    check(lines and all("timeout" in line["body"].lower() for line in lines), "the logs can be searched")
    impact = {i["service"] for i in ravi.get("/services/orders-db/impact")["impact"]}
    check({"checkout-api", "web-edge"} <= impact, "the map knows who notices when a database fails")
    check(len(ravi.get("/service-map")["calls"]) >= 10, "and who calls whom")
    current = next(s for s in ravi.get("/services").body if s["name"] == "search-index")
    edit = {"team": f"search {RUN}", "tier": current["tier"], "dependsOn": current["dependsOn"]}
    check(ada.put("/services/search-index", edit).status < 300, "a platform admin changed a team")
    team = lambda: next(s for s in ravi.get("/service-map")["services"] if s["name"] == "search-index")["team"]  # noqa: E731
    wait_for(lambda: team() == edit["team"], "and the map has it too", 30)
    word = f"zebra{RUN}"
    text = {"title": "How to tell", "text": f"The {word} counter stands still and nobody is served."}
    book = {"title": f"The {word} counter", "sections": [text]}
    check(ada.put("/runbooks/RB-90", book).status < 300, "a new runbook was saved")
    first = ravi.get(f"/runbooks?text={word}+counter+stands+still")["sections"][0]
    check(word in first["text"], "and is the best answer to its own words")
    report = ravi.get("/models")["anomaly"]
    check(
        report["falseAlarms"] < 0.02 and min(report["found"].values()) > 0.9, "the anomaly model has its test results"
    )
    runs = ravi.get("/agent-runs").body
    check(any(r["status"] == "DONE" and r["modelCalls"] for r in runs), "and the agents' runs are listed")


def records() -> None:
    entries = iris.get("/audit").body
    whole = iris.get("/audit/export").text.splitlines()
    actions = {json.loads(line)["action"] for line in whole}
    wanted = {"incident.opened", "incident.investigated", "change.requested", "change.approved", "runbook.saved"}
    check(wanted <= actions, f"the audit trail has it all {wanted - actions or ''}")
    check(iris.get("/audit/check")["intact"], "and it fits together")
    check(len(whole) >= len(entries) and json.loads(whole[0])["seq"] == 1, "it can be taken away as a file")
    file = wait_for(lambda: iris.get("/audit/archive").body, "and it is archived in locked files", 60, 2)[0]
    address = f"http://127.0.0.1:8333/opspilot-audit/{urllib.parse.quote(file['objectKey'])}"
    kept = compose("exec", "-T", "archive", "sh", "-c", f"wget -qO- {address} || echo refused")
    check("refused" in kept, "which nobody reads without a key")
    today = time.strftime("%Y-%m-%d", time.gmtime())
    report = f"/reports/reliability?from={today}&to={today}"
    rows = wait_for(lambda: ravi.get(report)["services"], "the reliability report has rows", 90, 2)
    check(any(r["service"] in ("web-edge", "checkout-api") for r in rows), "with the repaired service")
    changes = {c["action"]: c for c in ravi.get(report)["changes"]}
    check(changes["ROLLBACK"]["worked"] >= 1, "and the rollback that worked")
    table = ravi.get(report.replace("reliability?", "reliability/file?"))
    header = next(csv.reader(io.StringIO(table.text)))
    check("attachment" in table.headers["content-disposition"] and header[0] == "service", "and comes as a file")


def limits() -> None:
    with ThreadPoolExecutor(60) as pool:
        codes = list(pool.map(lambda _: bela.get("/services").status, range(160)))
    check(429 in codes and codes.count(200) >= 40, f"one person is limited ({codes.count(429)} of 160 refused)")
    check(ravi.get("/overview").status == 200, "and others are not affected")


def seen_from_outside() -> None:
    trace = ravi.get("/services/ledger-stream/evidence").headers["x-trace-id"]
    names = {"opspilot-gateway", "opspilot-api", "opspilot-agents"}

    def services() -> set[str]:
        found = call("GET", f"http://localhost:16686/api/traces/{trace}").body.get("data") or [{"processes": {}}]
        return {p["serviceName"] for p in found[0]["processes"].values()}

    wait_for(lambda: names <= services(), "one trace shows the gateway, the API and the agent service", 60)
    jobs = lambda: {m["metric"]["job"] for m in metric('count by (job) ({job=~"opspilot-.+"})')}  # noqa: E731
    parts = "gateway api agents tools telemetry catalog investigations history anomalies"
    wanted = {f"opspilot-{name}" for name in parts.split()}
    wait_for(lambda: wanted <= jobs(), "every service sends metrics", 90, 3)
    wait_for(lambda: metric("sum(gen_ai_client_token_usage_sum) > 0"), "and the AI gateway counts tokens", 60, 3)
    logs = "http://localhost:3100/loki/api/v1/query_range?limit=5&query="
    line = urllib.parse.quote('{service_name=~"opspilot-.+"}')
    wait_for(lambda: call("GET", logs + line).body.get("data", {}).get("result"), "log lines are kept together", 60)
    token = urllib.parse.quote('{service_name=~"opspilot-.+"} |~ "eyJ[A-Za-z0-9_-]{20}"')
    check(not call("GET", logs + token)["data"]["result"], "and none holds a token")
    dashboards = call("GET", "http://localhost:3001/api/search?query=OpsPilot").body
    check(any(d["uid"] == "opspilot" for d in dashboards), "Grafana has the dashboard")
    broken = [r["name"] for g in call("GET", "http://localhost:9090/api/v1/rules")["data"]["groups"]
              for r in g["rules"] if r["health"] == "err"]  # fmt: skip
    check(not broken, f"every alert rule works {broken or ''}")
    count = sql("SELECT count(*) FROM change WHERE status = 'NEEDS_PERSON'")
    check(count == "0", "no change was left in an unknown state")


def main() -> None:
    check(ROOT.exists() and sign_in("ravi"), "the sign-in service works")
    for part in (
        the_front_door,
        who_may_what,
        signed_and_once,
        from_fault_to_repair,
        what_the_guards_stop,
        a_change_that_does_not_help_is_undone,
        people_work_on_it,
        what_the_services_say,
        records,
        limits,
        seen_from_outside,
    ):
        print(f"\n== {part.__name__.replace('_', ' ')}", flush=True)
        part()
    print("\nEverything works together.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# Author: Animesh Kumar Dubey
"""Uses the platform in the kind cluster like its people do, through two forwarded ports: the gateway on
localhost:3000 and Keycloak on localhost:8084. A bad version of a real deployment goes out, and OpsPilot
takes it back after a second person agreed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra/e2e"))
from platform_client import ESTATE, Person, call, check, detail, wait_for

ravi, mona, ada = Person("ravi"), Person("mona"), Person("ada")


def kubectl(*command: str, namespace: str = "opspilot") -> subprocess.CompletedProcess:
    context = os.environ.get("KUBE_CONTEXT", "kind-kind")
    return subprocess.run(
        ["kubectl", "--context", context, "-n", namespace, *command],
        capture_output=True,
        text=True,
    )


def checkout() -> dict:
    found = kubectl("get", "deployment", "checkout", "-o", "json", namespace="opspilot-sandbox")
    return json.loads(found.stdout)


def ended(change: str) -> dict | None:
    found = ravi.get(f"/changes/{change}").body
    return found if found.get("finishedAt") else None


def asked(incident: str, service: str, action: str, **parameters: object) -> str:
    wish = {"service": service, "action": action, "parameters": parameters, "risk": "LOW",
            "reason": f"The check of the cluster wants to {action.lower()} {service}"}  # fmt: skip
    answer = ravi.post(f"/incidents/{incident}/changes", wish)
    check(
        answer.status == 202,
        f"ravi asked to {action.lower()} {service} ({answer.text[:150]})",
    )
    return answer["id"]


def main() -> None:
    wait_for(lambda: call("GET", "/").status == 200, "the gateway serves the console", 60)
    check(call("GET", "/api/v1/incidents").status == 401, "the API asks for a sign-in")
    for name in ("checkout", "ledger"):
        about = {"name": name, "team": "shop", "tier": 2, "language": None, "dependsOn": []}
        saved = ESTATE.send("/service-events", about)
        check(saved.status < 300, f"{name} is in the catalog ({saved.status} {saved.text[:100]})")
    edited = ada.put("/services/checkout", {"team": "shop-web", "tier": 3, "dependsOn": []})
    check(edited.status < 300, f"a platform admin changed its team ({edited.text[:100]})")

    good = checkout()["spec"]["template"]["spec"]["containers"][0]["image"]
    kubectl(
        "set",
        "image",
        "deployment/checkout",
        "web=redis:no-such-version",
        namespace="opspilot-sandbox",
    )
    incident = ESTATE.alert("checkout", "PodsCannotStart")["incidentId"]
    looked = lambda: detail(ravi, incident)["incident"]["status"] == "NEEDS_PERSON"  # noqa: E731
    wait_for(looked, "the agents looked, found no signals and asked a person", 240)

    other = ended_as(asked(incident, "ledger", "RESTART"), "SIMULATION_FAILED")
    check(
        "sandbox" in other["detail"].lower() or "service" in other["detail"].lower(),
        "which is not in the sandbox",
    )

    change = asked(incident, "checkout", "ROLLBACK")
    waits = lambda: ravi.get(f"/changes/{change}")["status"] == "WAITING_APPROVAL"  # noqa: E731
    wait_for(waits, "the cluster would accept it, and it waits for a second person", 90)
    check(
        checkout()["spec"]["template"]["spec"]["containers"][0]["image"] != good,
        "until then nothing changes",
    )
    mona.post(f"/changes/{change}/approvals", {"decision": "APPROVE", "note": None})
    kubectl("delete", "pod/opspilot-opspilot-api-0", "--grace-period=0", "--force")
    print("-- a pod of the API is killed right after the approval", flush=True)
    done = wait_for(lambda: ended(change), "the change ended", 240)
    check(
        done["status"] in ("VERIFIED", "UNDONE"),
        f"as {done['status'].lower()}: {done['detail']}",
    )
    if done["status"] == "UNDONE":  # The pod died between the command and its answer. A person asks again.
        change = asked(incident, "checkout", "ROLLBACK")
        wait_for(waits, "asked again", 90)
        mona.post(f"/changes/{change}/approvals", {"decision": "APPROVE", "note": None})
        ended_as(change, "VERIFIED")
    now = checkout()
    check(
        now["spec"]["template"]["spec"]["containers"][0]["image"] == good,
        "the good version runs again",
    )
    check(now["status"].get("readyReplicas") == 2, "on both pods")

    may = kubectl(
        "auth",
        "can-i",
        "patch",
        "deployments",
        "--as",
        "system:serviceaccount:opspilot:opspilot-sandbox",
    )
    check(may.stdout.strip() == "no", "the sandbox may not change the platform itself")
    stranger = "http://opspilot-sandbox:8092/health"
    refused = kubectl("exec", "deploy/redis", "--", "wget", "-T", "5", "-qO-", stranger)
    check(refused.returncode != 0, "and no stranger in the cluster reaches the sandbox")


def ended_as(change: str, status: str) -> dict:
    found = wait_for(lambda: ended(change), "it ended", 180)
    check(
        found["status"] == status,
        f"as {status.lower().replace('_', ' ')}: {found['detail']}",
    )
    return found


if __name__ == "__main__":
    main()

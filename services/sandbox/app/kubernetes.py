# Author: Animesh Kumar Dubey
"""The same four actions on real deployments, in one namespace of a Kubernetes cluster.

The service account of this pod may read and patch deployments there and nothing else, so even a
mistake here stays inside the sandbox (clouds/chart/templates/sandbox.yaml).
"""

from __future__ import annotations

import os
import ssl
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.actions import SETTINGS, Action, RefusedError, check

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
REVISION = "deployment.kubernetes.io/revision"
STRATEGIC = "application/strategic-merge-patch+json"
CREATING = {"ImagePullBackOff", "ErrImagePull", "CrashLoopBackOff", "CreateContainerConfigError"}


def in_cluster(namespace: str, account: Path = ACCOUNT, env: dict[str, str] | None = None) -> KubernetesTarget:
    env = dict(os.environ) if env is None else env
    address = f"https://{env['KUBERNETES_SERVICE_HOST']}:{env['KUBERNETES_SERVICE_PORT']}"

    class Token(httpx.Auth):
        def auth_flow(self, request: httpx.Request):
            # Kubernetes renews this file, so it is read each time.
            request.headers["Authorization"] = f"Bearer {(account / 'token').read_text().strip()}"
            yield request

    trusted = ssl.create_default_context(cafile=str(account / "ca.crt"))
    return KubernetesTarget(httpx.Client(base_url=address, auth=Token(), verify=trusted, timeout=8), namespace)


class KubernetesTarget:
    def __init__(self, http: httpx.Client, namespace: str) -> None:
        self.http, self.namespace = http, namespace
        self.path = f"/apis/apps/v1/namespaces/{namespace}"

    def _get(self, path: str, **query: str) -> dict:
        return self.http.get(path, params=query).raise_for_status().json()

    def _deployment(self, name: str) -> dict:
        return self._get(f"{self.path}/deployments/{name}")

    def _patch(self, name: str, body: dict, try_only: bool = False) -> dict:
        answer = self.http.patch(
            f"{self.path}/deployments/{name}",
            json=body,
            headers={"Content-Type": STRATEGIC},
            params={"dryRun": "All"} if try_only else {},
        )
        if answer.status_code in (400, 403, 409, 422):
            raise RefusedError(f"Kubernetes refuses it: {answer.json().get('message', answer.status_code)}")
        return answer.raise_for_status().json()

    def services(self) -> list[str]:
        found = self._get(f"{self.path}/deployments", labelSelector="opspilot.dev/sandbox=true")
        return [item["metadata"]["name"] for item in found["items"]]

    def facts(self, service: str) -> dict:
        return _facts(self._deployment(service))

    def _previous(self, deployment: dict) -> dict:
        """The pod template of the revision before this one."""
        now = int(deployment["metadata"]["annotations"][REVISION])
        sets = self._get(f"{self.path}/replicasets")["items"]
        older = [
            item
            for item in sets
            if deployment["metadata"]["uid"] in [o["uid"] for o in item["metadata"].get("ownerReferences", [])]
            and int(item["metadata"]["annotations"][REVISION]) < now
        ]
        if not older:
            raise RefusedError("There is no earlier version to go back to")
        return max(older, key=lambda item: int(item["metadata"]["annotations"][REVISION]))["spec"]["template"]

    def _body(self, action: Action, deployment: dict) -> dict:
        container = deployment["spec"]["template"]["spec"]["containers"][0]["name"]
        if action.kind == "SCALE":
            return {"spec": {"replicas": action.parameters["replicas"]}}
        if action.kind == "RESTART":
            now = datetime.now(UTC).isoformat()
            return _template(metadata={"annotations": {"kubectl.kubernetes.io/restartedAt": now}})
        if action.kind == "SET_CONFIG":
            setting = {"name": action.parameters["name"], "value": str(action.parameters["value"])}
            return _template(spec={"containers": [{"name": container, "env": [setting]}]})
        return _exactly(self._previous(deployment))

    def simulate(self, action: Action) -> dict:
        """The cluster checks the change with every rule it has, and does not keep it (a server-side dry run)."""
        check(action, self.services())
        deployment = self._deployment(action.service)
        before = _facts(deployment)
        try:
            after = _facts(self._patch(action.service, self._body(action, deployment), try_only=True))
        except RefusedError as why:
            return {"helps": False, "lookAheadSeconds": 0, "affected": [], "warnings": [str(why)], "signals": []}
        warnings = [] if after != before or action.kind == "RESTART" else ["Nothing would change"]
        return {
            "helps": not warnings,
            "lookAheadSeconds": 0,
            "affected": [],
            "warnings": warnings,
            "signals": [{"name": "replicas", "limit": None, "without": before["replicas"], "with": after["replicas"]}],
            "after": after,
        }

    def apply(self, action: Action) -> tuple[dict, dict]:
        check(action, self.services())
        deployment = self._deployment(action.service)
        after = self._patch(action.service, self._body(action, deployment))
        return _facts(deployment), _facts(after)

    def restore(self, action: Action, before: dict) -> dict:
        if action.kind == "RESTART":  # nothing about a restart can be taken back
            return self.facts(action.service)
        body = _exactly(before["template"]) if action.kind in ("ROLLBACK", "SET_CONFIG") else {"spec": {}}
        body["spec"]["replicas"] = before["replicas"]
        return _facts(self._patch(action.service, body))

    def health(self, service: str) -> dict:
        deployment = self._deployment(service)
        wanted, status = deployment["spec"]["replicas"], deployment.get("status", {})
        known = status.get("observedGeneration", 0) >= deployment["metadata"]["generation"]
        labels = ",".join(f"{k}={v}" for k, v in deployment["spec"]["selector"]["matchLabels"].items())
        pods = self._get(f"/api/v1/namespaces/{self.namespace}/pods", labelSelector=labels)["items"]
        broken = [
            pod["metadata"]["name"]
            for pod in pods
            for container in pod.get("status", {}).get("containerStatuses", [])
            if container.get("state", {}).get("waiting", {}).get("reason") in CREATING
        ]
        signals = [
            {"name": "replicas ready", "value": status.get("readyReplicas", 0), "limit": wanted,
             "ok": known and status.get("readyReplicas", 0) >= wanted},
            {"name": "replicas up to date", "value": status.get("updatedReplicas", 0), "limit": wanted,
             "ok": known and status.get("updatedReplicas", 0) >= wanted == status.get("replicas", 0)},
            {"name": "pods that cannot start", "value": len(broken), "limit": 0, "ok": not broken},
        ]  # fmt: skip
        return {"healthy": all(signal["ok"] for signal in signals), "signals": signals}


def _template(**content: Any) -> dict:
    return {"spec": {"template": content}}


def _exactly(template: dict) -> dict:
    """A patch that leaves nothing of the present containers behind, instead of mixing the two."""
    labels = {k: v for k, v in template["metadata"].get("labels", {}).items() if k != "pod-template-hash"}
    containers = [{"$patch": "replace"}, *template["spec"]["containers"]]
    return {"spec": {"template": {"metadata": {"labels": labels}, "spec": {"containers": containers}}}}


def _facts(deployment: dict) -> dict:
    template = deployment["spec"]["template"]
    first = template["spec"]["containers"][0]
    config = {e["name"]: int(e["value"]) for e in first.get("env", []) if e["name"] in SETTINGS and e.get("value")}
    return {
        "version": first["image"].rpartition(":")[2],
        "replicas": deployment["spec"]["replicas"],
        "config": config,
        "revision": deployment["metadata"].get("annotations", {}).get(REVISION),
        "template": {"metadata": {"labels": template["metadata"].get("labels", {})},
                     "spec": {"containers": template["spec"]["containers"]}},
    }  # fmt: skip

# Author: Animesh Kumar Dubey
"""The Kubernetes target against a small copy of the API. The kind job in CI uses a real cluster."""

import copy
import json
import ssl

import httpx
import pytest

from app.actions import Action, RefusedError
from app.kubernetes import REVISION, KubernetesTarget, in_cluster

BASE = "/apis/apps/v1/namespaces/sandbox"


def template(version, pool="40"):
    env = [{"name": "DB_POOL_SIZE", "value": pool}, {"name": "HOME", "value": "/app"}]
    container = {"name": "main", "image": f"registry:5000/shop:{version}", "env": env}
    return {"metadata": {"labels": {"app": "shop", "pod-template-hash": "abc"}}, "spec": {"containers": [container]}}


class Cluster:
    def __init__(self):
        self.deployment = {
            "metadata": {"name": "shop", "uid": "u-1", "generation": 2, "annotations": {REVISION: "3"}},
            "spec": {"replicas": 3, "selector": {"matchLabels": {"app": "shop"}}, "template": template("v3", "8")},
            "status": {"observedGeneration": 2, "replicas": 3, "readyReplicas": 3, "updatedReplicas": 3},
        }
        self.sets = [self.replica_set("1", "v1"), self.replica_set("2", "v2"), self.replica_set("3", "v3"),
                     self.replica_set("2", "other", "u-2")]  # fmt: skip
        self.pods = [{"metadata": {"name": "shop-1"}, "status": {"containerStatuses": [{"state": {"running": {}}}]}}]
        self.patches, self.refusal = [], None
        self.http = httpx.Client(base_url="https://cluster", transport=httpx.MockTransport(self.answer))

    @staticmethod
    def replica_set(revision, version, owner="u-1"):
        about = {"annotations": {REVISION: revision}, "ownerReferences": [{"uid": owner}]}
        return {"metadata": about, "spec": {"template": template(version)}}

    def answer(self, request):
        path = request.url.path
        if request.method == "PATCH":
            assert request.headers["Content-Type"] == "application/strategic-merge-patch+json"
            if self.refusal:
                return httpx.Response(self.refusal, json={"message": "exceeded quota: sandbox"})
            changed = self.merge(json.loads(request.content))
            if request.url.params.get("dryRun") != "All":
                self.patches.append(json.loads(request.content))
                self.deployment = changed
            return httpx.Response(200, json=changed)
        found = {
            f"{BASE}/deployments": {"items": [self.deployment]},
            f"{BASE}/deployments/shop": self.deployment,
            f"{BASE}/replicasets": {"items": self.sets},
            "/api/v1/namespaces/sandbox/pods": {"items": self.pods},
        }
        return httpx.Response(200, json=found[path])

    def merge(self, patch):
        after = copy.deepcopy(self.deployment)
        after["spec"]["replicas"] = patch["spec"].get("replicas", after["spec"]["replicas"])
        change = patch["spec"].get("template", {})
        containers = change.get("spec", {}).get("containers")
        if containers and containers[0] == {"$patch": "replace"}:
            after["spec"]["template"]["spec"]["containers"] = containers[1:]
        elif containers:
            env = {e["name"]: e for e in after["spec"]["template"]["spec"]["containers"][0]["env"]}
            env |= {e["name"]: e for e in containers[0]["env"]}
            after["spec"]["template"]["spec"]["containers"][0]["env"] = list(env.values())
        after["spec"]["template"]["metadata"] |= change.get("metadata", {})
        return after


@pytest.fixture
def cluster():
    return Cluster()


@pytest.fixture
def target(cluster):
    return KubernetesTarget(cluster.http, "sandbox")


def test_it_knows_the_deployments_of_the_sandbox(target):
    assert target.services() == ["shop"]
    facts = target.facts("shop")
    assert (facts["version"], facts["replicas"], facts["config"], facts["revision"]) == (
        "v3", 3, {"DB_POOL_SIZE": 8}, "3")  # fmt: skip


@pytest.mark.parametrize("action, changed", [
    (Action("ROLLBACK", "shop", {}), {"version": "v2", "config": {"DB_POOL_SIZE": 40}}),
    (Action("SCALE", "shop", {"replicas": 6}), {"replicas": 6}),
    (Action("SET_CONFIG", "shop", {"name": "DB_POOL_SIZE", "value": 40}), {"config": {"DB_POOL_SIZE": 40}}),
])  # fmt: skip
def test_a_change_is_tried_without_keeping_it_then_done_then_taken_back(cluster, target, action, changed):
    before = target.facts("shop")
    foretold = target.simulate(action)
    assert foretold["helps"] and changed.items() <= foretold["after"].items()
    assert cluster.patches == []

    was, after = target.apply(action)
    assert was == before
    assert changed.items() <= after.items() and changed.items() <= target.facts("shop").items()
    back = target.restore(action, was)
    assert {k: back[k] for k in ("version", "replicas", "config")} == {
        k: before[k] for k in ("version", "replicas", "config")
    }
    labels = cluster.deployment["spec"]["template"]["metadata"]["labels"]
    assert action.kind == "SCALE" or "pod-template-hash" not in labels


def test_a_restart_only_marks_the_pods(cluster, target):
    action = Action("RESTART", "shop", {})
    assert target.simulate(action)["helps"]
    was, _ = target.apply(action)
    marks = cluster.patches[0]["spec"]["template"]["metadata"]["annotations"]
    assert "kubectl.kubernetes.io/restartedAt" in marks
    target.apply(Action("SCALE", "shop", {"replicas": 6}))
    assert target.restore(action, was)["replicas"] == 6, "nothing about a restart can be taken back"


def test_what_the_cluster_refuses_does_not_help(cluster, target):
    same = target.simulate(Action("SCALE", "shop", {"replicas": 3}))
    assert (same["helps"], same["warnings"]) == (False, ["Nothing would change"])
    cluster.refusal = 403
    refused = target.simulate(Action("SCALE", "shop", {"replicas": 9}))
    assert (refused["helps"], refused["warnings"]) == (False, ["Kubernetes refuses it: exceeded quota: sandbox"])
    cluster.sets = cluster.sets[2:]
    with pytest.raises(RefusedError, match="no earlier version"):
        target.apply(Action("ROLLBACK", "shop", {}))


def test_health_is_the_rollout(cluster, target):
    assert target.health("shop")["healthy"]
    cluster.deployment["status"]["readyReplicas"] = 2
    assert not target.health("shop")["healthy"]
    cluster.deployment["status"]["readyReplicas"] = 3
    cluster.deployment["metadata"]["generation"] = 9
    assert not target.health("shop")["healthy"], "the cluster has not looked at the change yet"
    cluster.deployment["metadata"]["generation"] = 2
    waiting = {"state": {"waiting": {"reason": "CrashLoopBackOff"}}}
    cluster.pods.append({"metadata": {"name": "shop-2"}, "status": {"containerStatuses": [waiting]}})
    assert [s["name"] for s in target.health("shop")["signals"] if not s["ok"]] == ["pods that cannot start"]


def test_the_pod_signs_in_with_its_own_account(tmp_path, monkeypatch):
    (tmp_path / "token").write_text("first\n")
    trusted = []
    usual = ssl.create_default_context
    monkeypatch.setattr(ssl, "create_default_context", lambda **given: trusted.append(given) or usual())
    env = {"KUBERNETES_SERVICE_HOST": "10.0.0.1", "KUBERNETES_SERVICE_PORT": "6443"}
    target = in_cluster("sandbox", tmp_path, env)
    assert trusted[0] == {"cafile": str(tmp_path / "ca.crt")}
    assert str(target.http.base_url) == "https://10.0.0.1:6443"
    flow = target.http.auth.auth_flow
    assert next(flow(httpx.Request("GET", "https://x"))).headers["Authorization"] == "Bearer first"
    (tmp_path / "token").write_text("second")
    assert next(flow(httpx.Request("GET", "https://x"))).headers["Authorization"] == "Bearer second"

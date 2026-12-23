#!/usr/bin/env bash
# Author: Animesh Kumar Dubey
# Installs the whole chart into a kind cluster and uses it. Needs a cluster (kind create cluster) with
# the images opspilot-gateway, opspilot-api, opspilot-agents, opspilot-sandbox and opspilot-console in it,
# all with the tag "ci" (kind load docker-image).
set -Eeuo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
export KUBE_CONTEXT="${KUBE_CONTEXT:-kind-kind}"
kc() { kubectl --context "$KUBE_CONTEXT" -n opspilot "$@"; }

failed() {
  kc get pods -A -o wide || true
  kc get events --sort-by=.lastTimestamp | tail -n 30 || true
  for pod in $(kc get pods -o name); do echo "== $pod"; kc logs "$pod" --all-containers --tail=40 || true; done
}
trap failed ERR

echo "== neighbours"
kubectl --context "$KUBE_CONTEXT" create namespace opspilot
kc create configmap opspilot-realm --from-file="$ROOT/infra/keycloak/opspilot-realm.json"
kc create configmap archive-keys --from-file="$ROOT/infra/archive/s3.json"
kc create configmap clickhouse-reader --from-file="$ROOT/infra/clickhouse/reader.xml"
kc apply -f "$HERE/neighbours.yaml"
for name in postgres redis kafka archive keycloak clickhouse neo4j; do kc rollout status "deploy/$name" --timeout=300s; done
kc exec deploy/archive -- sh -c "echo 's3.bucket.create -name=opspilot-audit -withLock' | weed shell -master=127.0.0.1:9333"

echo "== the chart"
helm upgrade --install opspilot "$ROOT/clouds/chart" --kube-context "$KUBE_CONTEXT" \
  -n opspilot -f "$HERE/values.yaml" --wait --timeout 8m
kubectl --context "$KUBE_CONTEXT" -n opspilot-sandbox apply -f "$HERE/shop.yaml"
kubectl --context "$KUBE_CONTEXT" -n opspilot-sandbox rollout status deploy/checkout --timeout=120s
kc get pods -o wide

echo "== used from outside"
kc port-forward svc/opspilot-gateway 3000:8080 >/dev/null & FORWARDS=($!)
kc port-forward svc/keycloak 8084:8080 >/dev/null & FORWARDS+=($!)
trap 'kill "${FORWARDS[@]}" 2>/dev/null || true' EXIT
python3 "$HERE/check_cluster.py"

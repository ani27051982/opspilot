#!/usr/bin/env bash
# Author: Animesh Kumar Dubey
# Lints the chart, renders it for every cloud and with every option, and checks each object against
# its schema. The manifests in clouds/<cloud>/kubernetes are what the chart makes, for people who do not
# use Helm: "check_chart.sh write" writes them again, and without that they must be up to date.
# Needs helm and kubeconform.
set -euo pipefail
cd "$(dirname "$0")"
OUT="$(mktemp)"
CRDS='https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'

check() {
  echo "== $1"; shift
  helm lint chart "$@" >/dev/null 2> "$OUT.err" || { cat "$OUT.err"; exit 1; }
  # Helm tells on stderr about each file that it takes from policy/ and infra/models/.
  helm template opspilot chart --namespace opspilot "$@" > "$OUT" 2> "$OUT.err" || { cat "$OUT.err"; exit 1; }
  kubeconform -strict -summary -schema-location default -schema-location "$CRDS" < "$OUT"
  # A setting that no values file has becomes an empty value, which the schemas accept.
  if grep -nE 'value: *(null|<no value>)?\}?$' "$OUT"; then echo "a variable has no value"; exit 1; fi
}

for cloud in aws azure gcp; do
  check "$cloud" -f "$cloud/helm/values.yaml"
  FILE="$cloud/kubernetes/opspilot.yaml"
  if [[ "${1:-}" == write ]]; then { echo "# Author: Animesh Kumar Dubey"; echo "# Made by clouds/check_chart.sh write. Change the chart, not this file."; cat "$OUT"; } > "$FILE"; fi
  tail -n +3 "$FILE" | diff -q - "$OUT" >/dev/null || { echo "$FILE is old: run clouds/check_chart.sh write"; exit 1; }
done
check "a cluster on your own machine" -f kind/values.yaml
check "every other option" --set config.vectorStore.kind=pinecone,config.vectorStore.pineconeIndex=https://incidents-abc.svc.eu-west-1.pinecone.io \
  --set config.audit.keysFromSecret=true,sandbox.namespace=,sandbox.telemetryUrl=http://collector:4319 \
  --set sandbox.publicKey=key,sources.estate.tenant=northwind,sources.estate.secretKey=ESTATE_SECRET \
  --set config.kafka.securityProtocol=SASL_SSL,config.kafka.mechanism=SCRAM-SHA-512 \
  --set publicRoute.enabled=true,publicRoute.gatewayClassName=eg,publicRoute.tlsSecret= \
  --set networkPolicy.enabled=false,imagePullSecrets[0].name=registry
kubeconform -strict -summary -schema-location default kind/neighbours.yaml

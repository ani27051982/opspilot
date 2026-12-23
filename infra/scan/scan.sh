#!/usr/bin/env bash
# Author: Animesh Kumar Dubey
# Writes a software list (SBOM) per image with Syft and checks it with Grype, using grype.yaml.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$PWD/scan-results"
mkdir -p "$OUT"
status=0
for image in "$@"; do
  name="${image%%:*}"
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock anchore/syft:v1.58.0 \
    -q "docker:$image" -o cyclonedx-json > "$OUT/$name.cdx.json"
  echo "== $image"
  docker run --rm -v "$OUT:/out" -v "$HERE/grype.yaml:/grype.yaml:ro" -v grype-db:/db \
    -e GRYPE_DB_CACHE_DIR=/db anchore/grype:v0.124.0 -c /grype.yaml "sbom:/out/$name.cdx.json" \
    -o table -o json="/out/$name.findings.json" || status=1
done
exit "$status"

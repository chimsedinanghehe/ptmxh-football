#!/usr/bin/env bash
set -euo pipefail

if ! command -v cypher-shell >/dev/null 2>&1; then
  echo "cypher-shell is unavailable; use the NetworkX fallback documented in docs/architecture/DATA_SNAPSHOT_ANALYTICS.md"
  exit 2
fi

: "${NEO4J_URI:=bolt://localhost:7687}"
: "${NEO4J_USER:=neo4j}"
: "${NEO4J_PASSWORD:?Set NEO4J_PASSWORD}"

cypher-shell -a "$NEO4J_URI" -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" \
  "RETURN gds.version() AS gds_version"

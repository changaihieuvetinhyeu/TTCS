#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_ARGS=(-f "$ROOT_DIR/infra/compose.yaml" -f "$ROOT_DIR/infra/compose.dev.yaml")

cd "$ROOT_DIR"

echo "[1/3] Ensuring Postgres and Neo4j are up"
docker compose "${COMPOSE_ARGS[@]}" up -d postgres neo4j

echo "[2/3] Truncating legacy guideline/document data from Postgres"
docker compose "${COMPOSE_ARGS[@]}" exec -T postgres psql -U clinic -d clinic <<'SQL'
TRUNCATE TABLE
    chunk_entities,
    relations,
    entities,
    chunks,
    document_versions,
    documents,
    ingest_runs
RESTART IDENTITY CASCADE;
SQL

echo "[3/3] Clearing Neo4j before loading core KG"
docker compose "${COMPOSE_ARGS[@]}" exec -T neo4j cypher-shell -u neo4j -p clinic-neo4j-dev "MATCH (n) DETACH DELETE n"

echo "Legacy guideline data cleared from Postgres and Neo4j."

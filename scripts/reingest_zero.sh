#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_ARGS=(--profile jobs -f "$ROOT_DIR/infra/compose.yaml" -f "$ROOT_DIR/infra/compose.dev.yaml")
RESET_NEO4J="${RESET_NEO4J:-false}"
RESET_METADATA_DRAFTS="${RESET_METADATA_DRAFTS:-false}"

cd "$ROOT_DIR"

echo "[1/7] Ensuring required services are up"
docker compose "${COMPOSE_ARGS[@]}" up -d postgres

echo "[2/7] Applying semantic chunk metadata migration"
docker cp "$ROOT_DIR/infra/migrations/007_semantic_chunk_metadata.sql" clinic-postgres:/tmp/007_semantic_chunk_metadata.sql
docker exec clinic-postgres psql -U clinic -d clinic -f /tmp/007_semantic_chunk_metadata.sql

if [[ "$RESET_METADATA_DRAFTS" == "true" ]]; then
  echo "[3/7] Removing generated metadata drafts"
  find "$ROOT_DIR/data/kb/clean" -type f -name '*.meta.auto.yaml' -delete
else
  echo "[3/7] Preserving existing metadata drafts (set RESET_METADATA_DRAFTS=true to delete them)"
fi

echo "[4/7] Clearing ingest progress report"
docker compose "${COMPOSE_ARGS[@]}" run --rm ingest sh -lc 'rm -f /app/data/reports/ingest_progress.csv'

echo "[5/7] Resetting Postgres ingest state"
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

if [[ "$RESET_NEO4J" == "true" ]]; then
  echo "[6/7] Resetting Neo4j graph store"
  docker compose "${COMPOSE_ARGS[@]}" up -d neo4j
  docker compose "${COMPOSE_ARGS[@]}" exec -T neo4j cypher-shell -u neo4j -p clinic-neo4j-dev "MATCH (n) DETACH DELETE n"
else
  echo "[6/7] Skipping Neo4j reset (set RESET_NEO4J=true to clear it too)"
fi

echo "[7/7] Rebuilding and running ingest from zero"
docker compose "${COMPOSE_ARGS[@]}" build ingest
docker compose "${COMPOSE_ARGS[@]}" run --rm ingest

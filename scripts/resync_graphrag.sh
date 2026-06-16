#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_ARGS=(-f "$ROOT_DIR/infra/compose.yaml" -f "$ROOT_DIR/infra/compose.dev.yaml")

cd "$ROOT_DIR"

echo "[1/3] Rebuilding GraphRAG API"
docker compose "${COMPOSE_ARGS[@]}" build graphrag-api

echo "[2/3] Loading core KG into Neo4j (wipe + import)"
docker compose --profile jobs "${COMPOSE_ARGS[@]}" run --rm -e GRAPHRAG_SYNC_WIPE=true graphrag-sync

echo "[3/3] Recreating GraphRAG API"
docker compose "${COMPOSE_ARGS[@]}" up -d --force-recreate graphrag-api

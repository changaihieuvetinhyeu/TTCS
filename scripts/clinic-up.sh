#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

mode="${1:-default}"
if [[ "$mode" == "default" || "$mode" == "graph" || "$mode" == "jobs" ]]; then
  shift || true
fi

profiles=()
case "$mode" in
  default)
    ;;
  graph)
    profiles+=(--profile graph)
    ;;
  jobs)
    profiles+=(--profile jobs)
    ;;
  *)
    echo "Usage: scripts/clinic-up.sh [default|graph|jobs] [docker compose args...]" >&2
    exit 2
    ;;
esac

docker compose "${profiles[@]}" -f docker-compose.yml up -d --build "$@"
docker compose "${profiles[@]}" -f docker-compose.yml ps

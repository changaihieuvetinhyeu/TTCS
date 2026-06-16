#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INPUT_PATH="${1:-/work/input}"
OUTPUT_PATH="${2:-/work/output}"

shift $(( $# > 0 ? 1 : 0 )) || true
shift $(( $# > 0 ? 1 : 0 )) || true

cd "$ROOT_DIR"

cmd=(
  python /workspace/scripts/raganything_batch_parse.py
  "$INPUT_PATH"
  --output "$OUTPUT_PATH"
  --parser "${RAGANYTHING_PARSER:-mineru}"
  --method "${RAGANYTHING_METHOD:-auto}"
  --workers "${RAGANYTHING_WORKERS:-2}"
  --timeout "${RAGANYTHING_TIMEOUT_SEC:-900}"
  --skip-installation-check
)

RAGANYTHING_DEVICE_DEFAULT="${RAGANYTHING_DEVICE:-cuda:0}"
if [[ -n "${RAGANYTHING_DEVICE_DEFAULT:-}" ]]; then
  cmd+=(--device "$RAGANYTHING_DEVICE_DEFAULT")
fi
if [[ -n "${RAGANYTHING_LANG:-}" ]]; then
  cmd+=(--lang "$RAGANYTHING_LANG")
fi
if [[ -n "${RAGANYTHING_BACKEND:-}" ]]; then
  cmd+=(--backend "$RAGANYTHING_BACKEND")
fi

cmd+=("$@")

docker compose --profile jobs -f infra/compose.yaml -f infra/compose.dev.yaml run --rm raganything-parser "${cmd[@]}"

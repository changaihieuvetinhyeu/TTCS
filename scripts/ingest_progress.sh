#!/usr/bin/env bash
set -euo pipefail

REPORT_PATH="${1:-data/reports/ingest_progress.csv}"

if [[ ! -f "$REPORT_PATH" ]]; then
  echo "No ingest progress report found at $REPORT_PATH"
  exit 0
fi

tail -n 30 "$REPORT_PATH"

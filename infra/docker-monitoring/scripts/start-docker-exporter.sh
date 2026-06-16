#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$ROOT_DIR/data/docker-stats-exporter.pid"
LOG_FILE="$ROOT_DIR/data/docker-stats-exporter.log"
EXPORTER="$ROOT_DIR/exporter/docker_stats_exporter.py"
UNIT_NAME="clinic-docker-exporter.service"

mkdir -p "$ROOT_DIR/data"
: >"$LOG_FILE"
systemctl --user stop "$UNIT_NAME" >/dev/null 2>&1 || true
systemctl --user reset-failed "$UNIT_NAME" >/dev/null 2>&1 || true

systemd-run \
  --user \
  --unit "${UNIT_NAME%.service}" \
  --property="WorkingDirectory=$ROOT_DIR" \
  --property="Restart=always" \
  --property="RestartSec=5" \
  --property="StandardOutput=append:$LOG_FILE" \
  --property="StandardError=append:$LOG_FILE" \
  --setenv=FILTER_COMPOSE_PROJECT=infra \
  --setenv=HOST=0.0.0.0 \
  --setenv=PORT=9105 \
  python3 "$EXPORTER" >/dev/null

sleep 1

if ! systemctl --user is-active --quiet "$UNIT_NAME"; then
  echo "docker stats exporter failed to start"
  sed -n '1,80p' "$LOG_FILE" || true
  exit 1
fi

MAIN_PID="$(systemctl --user show -p MainPID --value "$UNIT_NAME")"
echo "$MAIN_PID" >"$PID_FILE"
echo "started docker stats exporter with pid $MAIN_PID"

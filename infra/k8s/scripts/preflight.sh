#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
STATUS=0

check_cmd() {
  local name="$1"
  if command -v "${name}" >/dev/null 2>&1; then
    echo "[ok] command ${name}: $(command -v "${name}")"
  else
    echo "[missing] command ${name}"
    STATUS=1
  fi
}

check_kubectl_stack() {
  if command -v kubectl >/dev/null 2>&1; then
    echo "[ok] command kubectl: $(command -v kubectl)"
    return
  fi
  if command -v k3s >/dev/null 2>&1; then
    echo "[ok] kubectl fallback via: $(command -v k3s) kubectl"
    return
  fi
  echo "[missing] kubectl or k3s"
  STATUS=1
}

check_path() {
  local path="$1"
  if [[ -e "${path}" ]]; then
    echo "[ok] path ${path}"
  else
    echo "[missing] path ${path}"
    STATUS=1
  fi
}

check_cmd docker
check_cmd k3s
check_kubectl_stack
check_cmd helm
check_cmd nvidia-smi

check_path /home/llm/models
check_path /home/llm/.cache/huggingface
check_path "${ROOT_DIR}/data"
check_path "${ROOT_DIR}/kg.csv"

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "--- GPUs ---"
  nvidia-smi -L || STATUS=1
fi

exit "${STATUS}"

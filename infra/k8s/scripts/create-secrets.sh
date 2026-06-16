#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
NAMESPACE="${NAMESPACE:-clinic}"

if command -v kubectl >/dev/null 2>&1; then
  KUBECTL=(kubectl)
elif command -v k3s >/dev/null 2>&1; then
  KUBECTL=(k3s kubectl)
else
  echo "kubectl or k3s is required" >&2
  exit 1
fi

create_secret() {
  local name="$1"
  local file="$2"

  if [[ ! -f "${ROOT_DIR}/${file}" ]]; then
    echo "Missing env file: ${ROOT_DIR}/${file}" >&2
    exit 1
  fi

  "${KUBECTL[@]}" -n "${NAMESPACE}" create secret generic "${name}" \
    --from-env-file="${ROOT_DIR}/${file}" \
    --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
}

"${KUBECTL[@]}" create namespace "${NAMESPACE}" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -

create_secret clinic-db-env infra/env/db.env
create_secret clinic-app-env infra/env/app.env
create_secret clinic-graphrag-env infra/env/graphrag.env
create_secret clinic-frontend-env infra/env/frontend.env
create_secret clinic-asr-env infra/env/asr.env
create_secret clinic-tts-env infra/env/tts.env
create_secret clinic-umls-env infra/env/umls.env

echo "Secrets updated in namespace ${NAMESPACE}"

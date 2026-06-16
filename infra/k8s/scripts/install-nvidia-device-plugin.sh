#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
MODE="${MODE:-dedicated}"
NAMESPACE="${NAMESPACE:-nvidia-device-plugin}"
RELEASE="${RELEASE:-nvdp}"
CHART_VERSION="${CHART_VERSION:-0.17.1}"

if command -v kubectl >/dev/null 2>&1; then
  KUBECTL=(kubectl)
elif command -v k3s >/dev/null 2>&1; then
  KUBECTL=(k3s kubectl)
else
  echo "kubectl or k3s is required" >&2
  exit 1
fi

case "${MODE}" in
  dedicated)
    VALUES_FILE="${ROOT_DIR}/infra/k8s/nvidia/nvidia-device-plugin-values.yaml"
    ;;
  timesliced)
    VALUES_FILE="${ROOT_DIR}/infra/k8s/nvidia/nvidia-device-plugin-timesliced-values.yaml"
    ;;
  *)
    echo "Unsupported MODE=${MODE}. Use dedicated or timesliced." >&2
    exit 1
    ;;
esac

helm repo add nvdp https://nvidia.github.io/k8s-device-plugin >/dev/null 2>&1 || true
helm repo update

"${KUBECTL[@]}" create namespace "${NAMESPACE}" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -

helm upgrade --install "${RELEASE}" nvdp/nvidia-device-plugin \
  --namespace "${NAMESPACE}" \
  --create-namespace \
  --version "${CHART_VERSION}" \
  --values "${VALUES_FILE}"

echo "Installed NVIDIA device plugin in ${MODE} mode"

#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
TAG="${TAG:-k3s}"
DOCKER_BIN="${DOCKER_BIN:-docker}"
IMPORT_TO_K3S="${IMPORT_TO_K3S:-true}"
BUILD_OPTIONAL_JOBS="${BUILD_OPTIONAL_JOBS:-true}"
USE_SUDO="${USE_SUDO:-true}"

if [[ "${IMPORT_TO_K3S}" == "true" ]]; then
  if [[ "${USE_SUDO}" == "true" ]]; then
    K3S_IMPORT_CMD=(sudo k3s ctr images import -)
  else
    K3S_IMPORT_CMD=(k3s ctr images import -)
  fi
fi

build_image() {
  local image="$1"
  local dockerfile="$2"
  local context="$3"

  echo "==> Building ${image}:${TAG}"
  "${DOCKER_BIN}" build \
    -f "${ROOT_DIR}/${dockerfile}" \
    -t "${image}:${TAG}" \
    "${ROOT_DIR}/${context}"

  if [[ "${IMPORT_TO_K3S}" == "true" ]]; then
    echo "==> Importing ${image}:${TAG} into K3s"
    "${DOCKER_BIN}" save "${image}:${TAG}" | "${K3S_IMPORT_CMD[@]}"
  fi
}

build_image clinic-graphrag services/graphrag/Dockerfile services/graphrag
build_image clinic-graphrag-umls services/graphrag/Dockerfile.umls services/graphrag
build_image clinic-asr services/asr/Dockerfile services/asr
build_image clinic-tts services/tts/Dockerfile services/tts
build_image clinic-web apps/web/Dockerfile.k8s .

if [[ "${BUILD_OPTIONAL_JOBS}" == "true" ]]; then
  build_image clinic-ingest services/ingest/Dockerfile services/ingest
  build_image clinic-raganything tools/raganything/Dockerfile .
fi

echo "Image build flow completed"

#!/usr/bin/env bash
set -euo pipefail

app_url="${APP_URL:-}"
api_base_url="${API_BASE_URL:-${app_url:+${app_url%/}/api}}"
api_health_url="${API_HEALTH_URL:-${api_base_url:+${api_base_url%/}/health}}"
smoke_retries="${SMOKE_RETRIES:-30}"
smoke_delay_seconds="${SMOKE_DELAY_SECONDS:-10}"
smoke_auth_header_name="${SMOKE_AUTH_HEADER_NAME:-}"
smoke_auth_header_value="${SMOKE_AUTH_HEADER_VALUE:-}"
smoke_retrieve_query="${SMOKE_RETRIEVE_QUERY:-metformin là gì}"
smoke_chat_question="${SMOKE_CHAT_QUESTION:-Tóm tắt ngắn về công dụng của metformin.}"
smoke_tts_text="${SMOKE_TTS_TEXT:-Bệnh nhân cần theo dõi huyết áp và SpO2 mỗi ngày.}"

if [[ -z "$app_url" && -z "$api_health_url" && -z "$api_base_url" ]]; then
  echo "APP_URL, API_BASE_URL or API_HEALTH_URL must be set"
  exit 1
fi

check_url() {
  local label="$1"
  local url="$2"
  local attempt

  for (( attempt=1; attempt<=smoke_retries; attempt++ )); do
    if curl --fail --silent --show-error --location "$url" > /dev/null; then
      echo "[OK] ${label} is reachable"
      return 0
    fi

    if (( attempt == smoke_retries )); then
      echo "[FAIL] ${label} did not respond after ${smoke_retries} attempts"
      return 1
    fi

    echo "[wait] ${label} not ready yet (${attempt}/${smoke_retries}), retrying in ${smoke_delay_seconds}s"
    sleep "$smoke_delay_seconds"
  done
}

auth_args=()
if [[ -n "$smoke_auth_header_name" && -n "$smoke_auth_header_value" ]]; then
  auth_args=(-H "${smoke_auth_header_name}: ${smoke_auth_header_value}")
fi

post_json() {
  local label="$1"
  local url="$2"
  local payload="$3"
  local outfile
  outfile="$(mktemp)"
  curl --fail --silent --show-error --location \
    "${auth_args[@]}" \
    -H "Content-Type: application/json" \
    -X POST \
    -d "$payload" \
    "$url" > "$outfile"
  echo "$outfile"
}

get_json() {
  local label="$1"
  local url="$2"
  local outfile
  outfile="$(mktemp)"
  curl --fail --silent --show-error --location \
    "${auth_args[@]}" \
    "$url" > "$outfile"
  echo "$outfile"
}

if [[ -n "$app_url" ]]; then
  echo "[1/2] checking app url: $app_url"
  check_url "app url" "$app_url"
fi

if [[ -n "$api_health_url" ]]; then
  echo "[2/5] checking api health url: $api_health_url"
  check_url "api health url" "$api_health_url"
fi

if [[ -n "$api_base_url" ]]; then
  echo "[3/5] retrieve smoke: ${api_base_url%/}/retrieve"
  retrieve_file="$(post_json "retrieve" "${api_base_url%/}/retrieve" "{\"query\":\"${smoke_retrieve_query}\",\"top_k\":3}")"
  python3 - "$retrieve_file" <<'PY'
import json, sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as handle:
    data = json.load(handle)
if not isinstance(data.get("results"), list):
    raise SystemExit("retrieve smoke failed: missing results")
print("[OK] retrieve smoke returned", len(data["results"]), "results")
PY

  echo "[4/5] chat smoke: ${api_base_url%/}/chat"
  chat_file="$(post_json "chat" "${api_base_url%/}/chat" "{\"question\":\"${smoke_chat_question}\",\"top_k\":3,\"language\":\"vi\"}")"
  python3 - "$chat_file" <<'PY'
import json, sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as handle:
    data = json.load(handle)
if not (data.get("answer") and data.get("mode")):
    raise SystemExit("chat smoke failed: missing answer or mode")
print("[OK] chat smoke returned mode=", data["mode"])
PY

  echo "[5/5] tts smoke config/test"
  tts_config_file="$(get_json "tts-config" "${api_base_url%/}/tts/config")"
  python3 - "$tts_config_file" <<'PY'
import json, sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as handle:
    data = json.load(handle)
print(json.dumps({"enabled": bool(data.get("enabled")), "language": data.get("language")}, ensure_ascii=False))
PY
  tts_enabled="$(python3 - "$tts_config_file" <<'PY'
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as handle:
    data = json.load(handle)
print("true" if data.get("enabled") else "false")
PY
)"
  if [[ "$tts_enabled" == "true" ]]; then
    tts_file="$(post_json "tts-test" "${api_base_url%/}/tts/test" "{\"text\":\"${smoke_tts_text}\",\"language\":\"vi\"}")"
    python3 - "$tts_file" <<'PY'
import json, sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as handle:
    data = json.load(handle)
required = ["normalized_text", "synthesis_text", "audio_base64"]
missing = [key for key in required if not data.get(key)]
if missing:
    raise SystemExit(f"tts smoke failed: missing {missing}")
print("[OK] tts smoke returned normalized and synthesis text")
PY
  else
    echo "[skip] TTS disabled on target, skipping /tts/test"
  fi
fi

echo "[OK] smoke checks passed"

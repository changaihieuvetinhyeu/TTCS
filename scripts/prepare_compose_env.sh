#!/usr/bin/env bash
set -euo pipefail

env_dir="${1:-infra/env}"

shopt -s nullglob
for example_path in "$env_dir"/*.env.example; do
  target_path="${example_path%.example}"
  if [[ ! -f "$target_path" ]]; then
    cp "$example_path" "$target_path"
  fi
done

#!/usr/bin/env bash
set -euo pipefail

find data/kb -type f -name '*.meta.auto.yaml' | sort

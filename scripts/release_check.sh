#!/usr/bin/env bash
set -euo pipefail

if [[ "${RELEASE_CHECK_MODE:-runtime}" == "ci" ]]; then
  echo "[1] workflow path check"
  test -f .github/workflows/ci.yaml

  echo "[2] shell syntax"
  bash -n tests/smoke/smoke_test.sh
  bash -n scripts/release_check.sh

  echo "[3] compose validation"
  make validate-compose

  echo "[4] eval assets present"
  test -f tests/evals/run_retrieval_eval.py
  test -f tests/evals/run_chat_eval.py
  test -f tests/evals/run_graph_eval.py
  test -f tests/evals/run_graphrag_eval.py

  echo "[5] eval scripts compile"
  python3 -m py_compile tests/evals/run_retrieval_eval.py tests/evals/run_chat_eval.py tests/evals/run_graph_eval.py tests/evals/run_graphrag_eval.py tests/evals/run_research_metrics_eval.py

  echo "[6] eval fixtures parse"
  python3 - <<'PY'
import json
from pathlib import Path
for path in Path("tests/evals").glob("*.json"):
    json.loads(path.read_text(encoding="utf-8"))
print("eval fixtures ok")
PY

  echo "[OK] release checks passed (ci mode)"
  exit 0
fi

if [[ "${RELEASE_CHECK_SKIP_SMOKE:-false}" != "true" ]]; then
  echo "[1] smoke test"
  bash tests/smoke/smoke_test.sh
fi

if [[ "${RUN_LEGACY_EVALS:-false}" == "true" ]]; then
  echo "[2] retrieval eval"
  python3 tests/evals/run_retrieval_eval.py

  echo "[3] chat eval"
  python3 tests/evals/run_chat_eval.py

  echo "[4] graph eval"
  python3 tests/evals/run_graph_eval.py
fi

if [[ "${RUN_GRAPHRAG_EVALS:-true}" == "true" ]]; then
  echo "[5] graphrag eval"
  python3 tests/evals/run_graphrag_eval.py
fi

echo "[OK] release checks passed"

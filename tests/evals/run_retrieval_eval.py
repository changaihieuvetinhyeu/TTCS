import json
import os
import sys

import requests

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8080").rstrip("/")
API_URL = f"{API_BASE_URL}/retrieve"
AUTH_HEADER_NAME = os.environ.get("API_AUTH_HEADER_NAME", "").strip()
AUTH_HEADER_VALUE = os.environ.get("API_AUTH_HEADER_VALUE", "").strip()


def build_headers() -> dict[str, str]:
    if AUTH_HEADER_NAME and AUTH_HEADER_VALUE:
        return {AUTH_HEADER_NAME: AUTH_HEADER_VALUE}
    return {}

with open("tests/evals/retrieval_eval.json", "r", encoding="utf-8") as f:
    cases = json.load(f)

passed = 0

for case in cases:
    payload = {
        "query": case["query"],
        "top_k": 5,
        "language": "vi",
    }
    resp = requests.post(API_URL, json=payload, timeout=120, headers=build_headers())
    resp.raise_for_status()
    data = resp.json()

    titles = [r["title"] for r in data["results"][:3]]
    ok = case["must_have_title"] in titles

    print("=" * 80)
    print("QUERY:", case["query"])
    print("EXPECTED:", case["must_have_title"])
    print("TOP3:", titles)
    print("PASS:", ok)

    if ok:
        passed += 1

print("=" * 80)
print(f"PASSED {passed}/{len(cases)}")

if passed != len(cases):
    sys.exit(1)

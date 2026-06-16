import json
import os
import re
import sys
import requests

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8080").rstrip("/")
API_URL = f"{API_BASE_URL}/chat"
AUTH_HEADER_NAME = os.environ.get("API_AUTH_HEADER_NAME", "").strip()
AUTH_HEADER_VALUE = os.environ.get("API_AUTH_HEADER_VALUE", "").strip()


def build_headers() -> dict[str, str]:
    if AUTH_HEADER_NAME and AUTH_HEADER_VALUE:
        return {AUTH_HEADER_NAME: AUTH_HEADER_VALUE}
    return {}

with open("tests/evals/chat_eval.json", "r", encoding="utf-8") as f:
    cases = json.load(f)

passed = 0

for case in cases:
    resp = requests.post(
        API_URL,
        json={"question": case["question"], "top_k": 5, "language": "vi"},
        headers=build_headers(),
        timeout=120,
    )
    resp.raise_for_status()
    data = resp.json()

    ok = True

    if "must_mode" in case:
        ok = ok and data["mode"] == case["must_mode"]

    if "must_not_mode" in case:
        ok = ok and data["mode"] != case["must_not_mode"]

    if "must_contain" in case:
        answer = data.get("answer", "")
        ok = ok and all(token in answer for token in case["must_contain"])

    if case.get("must_have_citation"):
        answer = data.get("answer", "")
        ok = ok and bool(re.search(r"\[S\d+\]", answer))

    if case.get("must_not_contain"):
        answer = data.get("answer", "")
        ok = ok and all(token not in answer for token in case["must_not_contain"])

    print("=" * 80)
    print("QUESTION:", case["question"])
    print("MODE:", data.get("mode"))
    print("ANSWER:", data.get("answer"))
    print("PASS:", ok)

    if ok:
        passed += 1

print("=" * 80)
print(f"PASSED {passed}/{len(cases)}")

if passed != len(cases):
    sys.exit(1)

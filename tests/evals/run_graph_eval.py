import json
import os
import re
import sys

import requests

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8080").rstrip("/")
RETRIEVE_API_URL = f"{API_BASE_URL}/retrieve"
CHAT_API_URL = f"{API_BASE_URL}/chat"
NEIGHBOR_API_URL = f"{API_BASE_URL}/graph/neighbors"
AUTH_HEADER_NAME = os.environ.get("API_AUTH_HEADER_NAME", "").strip()
AUTH_HEADER_VALUE = os.environ.get("API_AUTH_HEADER_VALUE", "").strip()


def build_headers() -> dict[str, str]:
    if AUTH_HEADER_NAME and AUTH_HEADER_VALUE:
        return {AUTH_HEADER_NAME: AUTH_HEADER_VALUE}
    return {}


with open("tests/evals/graph_eval.json", "r", encoding="utf-8") as f:
    cases = json.load(f)


def run_case(case: dict) -> bool:
    case_type = case["type"]

    if case_type == "route":
        resp = requests.post(
            RETRIEVE_API_URL,
            json={"query": case["query"], "top_k": 5, "language": "vi"},
            headers=build_headers(),
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()
        actual = data.get("retrieval_meta", {}).get("router_mode")
        print("QUERY:", case["query"])
        print("EXPECTED MODE:", case["expected_mode"])
        print("ACTUAL MODE:", actual)
        return actual == case["expected_mode"]

    if case_type == "entity_match":
        resp = requests.post(
            RETRIEVE_API_URL,
            json={"query": case["query"], "top_k": 5, "language": "vi"},
            headers=build_headers(),
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()
        actual = {
            item["name"]
            for item in data.get("retrieval_meta", {}).get("matched_entities", [])
        }
        print("QUERY:", case["query"])
        print("EXPECTED ENTITIES:", case["expected_entities"])
        print("ACTUAL ENTITIES:", sorted(actual))
        return all(entity in actual for entity in case["expected_entities"])

    if case_type == "neighbors":
        resp = requests.get(
            NEIGHBOR_API_URL,
            params={"name": case["entity"], "limit": 20},
            headers=build_headers(),
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()
        relations = [item["relation_type"] for item in data.get("results", [])]
        print("ENTITY:", case["entity"])
        print("EXPECTED RELATION:", case["must_have_relation"])
        print("ACTUAL RELATIONS:", relations)
        return case["must_have_relation"] in relations

    if case_type == "citation_grounding":
        resp = requests.post(
            CHAT_API_URL,
            json={"question": case["question"], "top_k": 5, "language": "vi"},
            headers=build_headers(),
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()
        answer = data.get("answer", "")
        has_citation = bool(re.search(r"\[S\d+\]", answer))
        print("QUESTION:", case["question"])
        print("ANSWER:", answer)
        print("HAS CITATION:", has_citation)
        return has_citation == case["must_have_citation"]

    raise ValueError(f"Unsupported graph eval type: {case_type}")


passed = 0

for case in cases:
    print("=" * 80)
    ok = run_case(case)
    print("PASS:", ok)
    if ok:
        passed += 1

print("=" * 80)
print(f"PASSED {passed}/{len(cases)}")

if passed != len(cases):
    sys.exit(1)

import json
import os
import re
import sys
from pathlib import Path

import requests

API_BASE_URL = (
    os.environ.get("GRAPHRAG_API_BASE_URL")
    or os.environ.get("API_BASE_URL")
    or "http://localhost:8090"
).rstrip("/")
RETRIEVE_API_URL = f"{API_BASE_URL}/retrieve"
CHAT_API_URL = f"{API_BASE_URL}/chat"
EVAL_PATH = Path("tests/evals/graphrag_eval.json")
AUTH_HEADER_NAME = os.environ.get("API_AUTH_HEADER_NAME", "").strip()
AUTH_HEADER_VALUE = os.environ.get("API_AUTH_HEADER_VALUE", "").strip()

LOW_VALUE_SECTIONS = {
    "mục lục",
    "lời giới thiệu",
    "lời nói đầu",
    "general",
}

LOW_VALUE_TITLE_PATTERNS = (
    r"^bộ y tế$",
    r"^quyết định$",
    r"^syt_.*",
)


def normalize(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def is_low_value_chunk(item: dict) -> bool:
    section = normalize(item.get("section_title"))
    title = normalize(item.get("title"))
    content = normalize(item.get("content"))

    if section in LOW_VALUE_SECTIONS:
        return True
    if any(re.search(pattern, title) for pattern in LOW_VALUE_TITLE_PATTERNS):
        return True
    if content.count("(trang") >= 3:
        return True
    return False


def load_cases() -> list[dict]:
    with EVAL_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def require_any_contains(haystacks: list[str], needles: list[str]) -> bool:
    normalized_haystacks = [normalize(item) for item in haystacks]
    normalized_needles = [normalize(item) for item in needles]
    return any(needle in haystack for needle in normalized_needles for haystack in normalized_haystacks)


def build_headers() -> dict[str, str]:
    if AUTH_HEADER_NAME and AUTH_HEADER_VALUE:
        return {AUTH_HEADER_NAME: AUTH_HEADER_VALUE}
    return {}


def run_retrieve_case(case: dict) -> tuple[bool, dict]:
    resp = requests.post(
        RETRIEVE_API_URL,
        json={"query": case["query"], "top_k": case.get("top_k", 5)},
        headers=build_headers(),
        timeout=120,
    )
    resp.raise_for_status()
    data = resp.json()
    results = data.get("results", [])
    top_n = case.get("top_n", 3)
    top_results = results[:top_n]

    checks: list[bool] = []

    expected_titles_any = case.get("expected_titles_any", [])
    if expected_titles_any:
        checks.append(require_any_contains([item.get("title", "") for item in top_results], expected_titles_any))

    expected_terms_top_any = case.get("expected_terms_top_any", [])
    if expected_terms_top_any and top_results:
        checks.append(
            require_any_contains(
                [
                    top_results[0].get("title", ""),
                    top_results[0].get("section_title", ""),
                    top_results[0].get("content", ""),
                ],
                expected_terms_top_any,
            )
        )

    min_non_junk_top = case.get("min_non_junk_top")
    if min_non_junk_top is not None:
        non_junk = sum(1 for item in top_results if not is_low_value_chunk(item))
        checks.append(non_junk >= min_non_junk_top)

    if case.get("forbid_junk_top1") and top_results:
        checks.append(not is_low_value_chunk(top_results[0]))

    return all(checks), data


def run_chat_case(case: dict) -> tuple[bool, dict]:
    resp = requests.post(
        CHAT_API_URL,
        json={"question": case["question"], "top_k": case.get("top_k", 5)},
        headers=build_headers(),
        timeout=120,
    )
    resp.raise_for_status()
    data = resp.json()
    answer = data.get("answer", "")
    citations = data.get("citations", [])

    checks: list[bool] = []

    answer_must_contain_any = case.get("answer_must_contain_any", [])
    if answer_must_contain_any:
        checks.append(require_any_contains([answer], answer_must_contain_any))

    answer_must_contain_all = case.get("answer_must_contain_all", [])
    if answer_must_contain_all:
        checks.append(all(normalize(term) in normalize(answer) for term in answer_must_contain_all))

    min_citations = case.get("min_citations")
    if min_citations is not None:
        checks.append(len(citations) >= min_citations)

    min_non_junk_citations = case.get("min_non_junk_citations")
    if min_non_junk_citations is not None:
        checks.append(sum(1 for item in citations if not is_low_value_chunk(item)) >= min_non_junk_citations)

    citation_titles_any = case.get("citation_titles_any", [])
    if citation_titles_any:
        checks.append(require_any_contains([item.get("title", "") for item in citations], citation_titles_any))

    return all(checks), data


def main() -> None:
    cases = load_cases()
    passed = 0

    for case in cases:
        print("=" * 80)
        print("CASE:", case["name"])

        retrieve_ok, retrieve_data = run_retrieve_case(case["retrieve"])
        print("RETRIEVE QUERY:", case["retrieve"]["query"])
        print(
            "TOP RESULTS:",
            [
                {
                    "title": item.get("title"),
                    "section_title": item.get("section_title"),
                    "score": round(float(item.get("score") or 0.0), 4),
                }
                for item in retrieve_data.get("results", [])[:3]
            ],
        )
        print("RETRIEVE PASS:", retrieve_ok)

        chat_ok = True
        chat_data = None
        if "chat" in case:
            chat_ok, chat_data = run_chat_case(case["chat"])
            print("CHAT QUESTION:", case["chat"]["question"])
            print("ANSWER:", chat_data.get("answer"))
            print(
                "CITATIONS:",
                [
                    {
                        "title": item.get("title"),
                        "section_title": item.get("section_title"),
                    }
                    for item in chat_data.get("citations", [])[:5]
                ],
            )
            print("CHAT PASS:", chat_ok)

        case_ok = retrieve_ok and chat_ok
        print("PASS:", case_ok)
        if case_ok:
            passed += 1

    print("=" * 80)
    print(f"PASSED {passed}/{len(cases)}")

    if passed != len(cases):
        sys.exit(1)


if __name__ == "__main__":
    main()

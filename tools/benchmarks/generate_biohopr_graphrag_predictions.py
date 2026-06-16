#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests


DEFAULT_BENCHMARK = Path("data/benchmarks/biohopr/test.jsonl")
DEFAULT_OUTPUT = Path("outputs/biohopr_eval/predictions.graphrag.jsonl")

PAIR_RELATIONS = {
    frozenset(["drug", "gene/protein"]): ["drug_protein"],
    frozenset(["disease", "gene/protein"]): ["disease_protein"],
    frozenset(["drug", "effect/phenotype"]): ["drug_effect"],
    frozenset(["disease", "effect/phenotype"]): [
        "disease_phenotype_positive",
        "disease_phenotype_negative",
    ],
    frozenset(["disease", "disease"]): ["disease_disease"],
    frozenset(["gene/protein", "gene/protein"]): ["protein_protein"],
}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    done: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("id"):
                done.add(str(row["id"]))
    return done


def strip_thinking(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.split(r"<think>", text, maxsplit=1, flags=re.IGNORECASE)[0]
    return text.strip()


def clean_entity_answer(text: str) -> str:
    cleaned = strip_thinking(str(text or ""))
    cleaned = re.sub(r"^```(?:json|text)?\s*", "", cleaned.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = re.sub(r"(?i)^\s*(answer|the answer is|answers?)\s*:\s*", "", cleaned).strip()
    cleaned = cleaned.strip().strip("\"'`")

    if cleaned.startswith("{") or cleaned.startswith("["):
        try:
            parsed = json.loads(cleaned)
        except Exception:
            parsed = None
        if isinstance(parsed, list) and parsed:
            cleaned = str(parsed[0])
        elif isinstance(parsed, dict):
            for key in ("answer", "answers", "entity", "entities", "prediction", "output"):
                value = parsed.get(key)
                if isinstance(value, list) and value:
                    cleaned = str(value[0])
                    break
                if isinstance(value, str) and value.strip():
                    cleaned = value
                    break

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        line = re.sub(r"^\s*[-*•]\s*", "", line)
        line = re.sub(r"^\s*\d+[\.)]\s*", "", line)
        if line:
            cleaned = line
            break

    if ";" in cleaned:
        cleaned = cleaned.split(";", 1)[0]
    cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(" .,\t\r\n\"'")
    return cleaned


def wait_http_ok(url: str, *, timeout_sec: int, name: str) -> None:
    deadline = time.time() + timeout_sec
    last_error = ""
    while time.time() < deadline:
        try:
            response = requests.get(url, timeout=5)
            if response.status_code < 500:
                return
            last_error = f"HTTP {response.status_code}"
        except Exception as exc:
            last_error = repr(exc)
        time.sleep(2)
    raise RuntimeError(f"{name} is not ready after {timeout_sec}s: {last_error}")


class Neo4jHttpClient:
    def __init__(self, endpoint: str, username: str, password: str, timeout: int) -> None:
        self.endpoint = endpoint
        self.auth = (username, password)
        self.timeout = timeout

    def run(self, statement: str, parameters: dict[str, Any]) -> list[list[Any]]:
        payload = {"statements": [{"statement": statement, "parameters": parameters}]}
        response = requests.post(self.endpoint, auth=self.auth, json=payload, timeout=self.timeout)
        response.raise_for_status()
        body = response.json()
        errors = body.get("errors") or []
        if errors:
            raise RuntimeError(errors)
        results = body.get("results") or []
        if not results:
            return []
        return [item.get("row", []) for item in results[0].get("data", [])]


def drug_disease_relations(question: str) -> list[str]:
    q = question.casefold()
    if "contraindicat" in q:
        return ["contraindication"]
    if "side effect" in q:
        return ["indication", "off-label use"]
    if "treat" in q or "therapy" in q:
        return ["indication", "off-label use"]
    return ["indication", "off-label use", "contraindication"]


def relation_types_for_pair(left_type: str, right_type: str, question: str) -> list[str]:
    pair = frozenset([left_type, right_type])
    if pair == frozenset(["drug", "disease"]):
        return drug_disease_relations(question)
    return PAIR_RELATIONS.get(pair, [])


GRAPH_PATH_QUERY = """
MATCH (anchor:Entity)
WHERE anchor.entity_type = $anchor_type
  AND anchor.name_lc = $anchor_name_lc
MATCH (anchor)-[r1:RELATION]-(mid:Entity)
WHERE mid.entity_type = $mid_type
  AND r1.relation_type IN $r1_types
MATCH (mid)-[r2:RELATION]-(target:Entity)
WHERE target.entity_type = $target_type
  AND r2.relation_type IN $r2_types
  AND target.entity_key <> anchor.entity_key
  AND target.entity_key <> mid.entity_key
WITH
  anchor,
  mid,
  target,
  collect(DISTINCT r1.relation_type) AS r1_types_seen,
  collect(DISTINCT r2.relation_type) AS r2_types_seen,
  max(
    CASE WHEN r1.relation_type = 'indication' THEN 80
         WHEN r1.relation_type = 'off-label use' THEN 50
         ELSE 0 END +
    CASE WHEN r2.relation_type = 'indication' THEN 80
         WHEN r2.relation_type = 'off-label use' THEN 50
         ELSE 0 END
  ) AS score
RETURN
  target.name AS answer,
  target.entity_type AS answer_type,
  mid.name AS intermediate,
  mid.entity_type AS intermediate_type,
  anchor.name AS anchor,
  anchor.entity_type AS anchor_type,
  r1_types_seen,
  r2_types_seen,
  score
ORDER BY score DESC, size(target.name) ASC, answer ASC
LIMIT $limit
"""


def graph_path_candidates(client: Neo4jHttpClient, row: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    question = str(row.get("question_single") or "")
    anchor_name = str(row.get("hop2") or "").strip()
    anchor_type = str(row.get("hop2_type") or "").strip()
    mid_type = str(row.get("hop1_type") or "").strip()
    target_type = str(row.get("target_type") or "").strip()
    if not all([question, anchor_name, anchor_type, mid_type, target_type]):
        return []

    r1_types = relation_types_for_pair(anchor_type, mid_type, question)
    r2_types = relation_types_for_pair(mid_type, target_type, question)
    if not r1_types or not r2_types:
        return []

    rows = client.run(
        GRAPH_PATH_QUERY,
        {
            "anchor_name_lc": anchor_name.casefold(),
            "anchor_type": anchor_type,
            "mid_type": mid_type,
            "target_type": target_type,
            "r1_types": r1_types,
            "r2_types": r2_types,
            "limit": limit,
        },
    )
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in rows:
        if not item:
            continue
        answer = str(item[0] or "").strip()
        key = answer.casefold()
        if not answer or key in seen:
            continue
        seen.add(key)
        candidates.append(
            {
                "answer": answer,
                "answer_type": item[1],
                "intermediate": item[2],
                "intermediate_type": item[3],
                "anchor": item[4],
                "anchor_type": item[5],
                "r1_types": item[6],
                "r2_types": item[7],
                "score": item[8],
            }
        )
    return candidates


def retrieve_context(retrieve_url: str, row: dict[str, Any], *, top_k: int, timeout: int) -> dict[str, Any]:
    payload = {
        "query": str(row.get("question_single") or "").strip(),
        "top_k": top_k,
        "rewrite_query": False,
        "query_domain": "medical",
    }
    response = requests.post(retrieve_url, json=payload, timeout=timeout)
    response.raise_for_status()
    return response.json()


def compact_context(retrieved: dict[str, Any], *, max_chars: int) -> str:
    lines: list[str] = []
    for fact in retrieved.get("graph_facts") or []:
        source = fact.get("source")
        source_type = fact.get("source_type")
        relation = fact.get("relation_type") or fact.get("heading")
        target = fact.get("target")
        target_type = fact.get("target_type")
        if source and target:
            lines.append(f"{source} [{source_type}] --{relation}--> {target} [{target_type}]")
    for hit in retrieved.get("results") or []:
        content = str(hit.get("content") or "").strip()
        if content:
            lines.append(content)

    out: list[str] = []
    total = 0
    for line in lines:
        if line in out:
            continue
        if total + len(line) + 1 > max_chars:
            break
        out.append(line)
        total += len(line) + 1
    return "\n".join(out)


def call_vllm(
    *,
    vllm_url: str,
    model: str,
    api_key: str,
    question: str,
    target_type: str,
    context: str,
    max_new_tokens: int,
    timeout: int,
) -> str:
    messages = [
        {
            "role": "system",
            "content": (
                "You answer BioHopR biomedical graph benchmark questions. "
                "Return exactly one biomedical entity name. "
                "Do not explain. Do not use markdown. Do not reveal reasoning. "
                "Do not output <think> tags."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Question:\n{question}\n\n"
                f"Target entity type: {target_type}\n\n"
                "Retrieved graph context:\n"
                f"{context}\n\n"
                "Answer with exactly one entity name:"
            ),
        },
    ]
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.0,
        "max_tokens": max_new_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    response = requests.post(vllm_url, headers=headers, json=payload, timeout=timeout)
    response.raise_for_status()
    body = response.json()
    text = body["choices"][0]["message"]["content"]
    return clean_entity_answer(text)


def infer_health_url(url: str, suffix: str = "/health") -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{suffix}"


def write_row(handle: Any, row: dict[str, Any]) -> None:
    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    handle.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate BioHopR GraphRAG predictions with clean graph retrieval.")
    parser.add_argument("--benchmark-jsonl", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--output-jsonl", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--retrieve-url", default="http://127.0.0.1:8090/retrieve")
    parser.add_argument("--vllm-url", default="http://127.0.0.1:8000/v1/chat/completions")
    parser.add_argument("--vllm-model", default="qwen3_5_9b_awq")
    parser.add_argument("--vllm-api-key", default="local-dev")
    parser.add_argument("--neo4j-http-url", default="http://127.0.0.1:7474/db/neo4j/tx/commit")
    parser.add_argument("--neo4j-username", default="neo4j")
    parser.add_argument("--neo4j-password", default="clinic-neo4j-dev")
    parser.add_argument(
        "--strategy",
        choices=["graph-path-first", "graph-path-only", "retrieve-llm"],
        default="graph-path-first",
    )
    parser.add_argument("--top-k", type=int, default=20)
    parser.add_argument("--graph-path-limit", type=int, default=20)
    parser.add_argument("--max-context-chars", type=int, default=6000)
    parser.add_argument("--max-new-tokens", type=int, default=48)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--wait-timeout", type=int, default=240)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--include-meta", action="store_true")
    parser.add_argument("--progress-every", type=int, default=25)
    args = parser.parse_args()

    rows = load_jsonl(args.benchmark_jsonl)
    if args.limit is not None:
        rows = rows[: args.limit]

    args.output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done_ids = load_done_ids(args.output_jsonl) if args.resume else set()
    mode = "a" if args.resume else "w"

    use_graph = args.strategy in {"graph-path-first", "graph-path-only"}
    use_llm = args.strategy in {"graph-path-first", "retrieve-llm"}
    graph_client = Neo4jHttpClient(
        args.neo4j_http_url,
        args.neo4j_username,
        args.neo4j_password,
        args.timeout,
    )

    if use_graph:
        graph_client.run("RETURN 1 AS ok", {})
    if use_llm:
        wait_http_ok(infer_health_url(args.retrieve_url), timeout_sec=args.wait_timeout, name="GraphRAG API")
        wait_http_ok(infer_health_url(args.vllm_url), timeout_sec=args.wait_timeout, name="vLLM API")

    started = time.time()
    written = 0
    modes: dict[str, int] = {}
    with args.output_jsonl.open(mode, encoding="utf-8") as handle:
        for idx, row in enumerate(rows, start=1):
            row_id = str(row.get("id") or idx)
            if row_id in done_ids:
                continue

            out: dict[str, Any] = {"id": row_id, "generated": ""}
            try:
                graph_candidates: list[dict[str, Any]] = []
                if use_graph:
                    graph_candidates = graph_path_candidates(graph_client, row, args.graph_path_limit)
                    if graph_candidates:
                        out["generated"] = clean_entity_answer(graph_candidates[0]["answer"])
                        out["mode"] = "graph_path"
                        if args.include_meta:
                            out["graph_candidates"] = graph_candidates[:5]

                if not out["generated"] and use_llm:
                    retrieved = retrieve_context(args.retrieve_url, row, top_k=args.top_k, timeout=args.timeout)
                    context = compact_context(retrieved, max_chars=args.max_context_chars)
                    out["generated"] = call_vllm(
                        vllm_url=args.vllm_url,
                        model=args.vllm_model,
                        api_key=args.vllm_api_key,
                        question=str(row.get("question_single") or ""),
                        target_type=str(row.get("target_type") or ""),
                        context=context,
                        max_new_tokens=args.max_new_tokens,
                        timeout=args.timeout,
                    )
                    out["mode"] = "retrieve_llm"
                    if args.include_meta:
                        out["retrieval_meta"] = retrieved.get("retrieval_meta")
                        out["graph_fact_count"] = len(retrieved.get("graph_facts") or [])
                        out["hit_count"] = len(retrieved.get("results") or [])

                if not out.get("mode"):
                    out["mode"] = "no_answer"
            except Exception as exc:
                out["error"] = repr(exc)
                out["mode"] = "error"

            write_row(handle, out)
            written += 1
            modes[out["mode"]] = modes.get(out["mode"], 0) + 1
            if args.progress_every and written % args.progress_every == 0:
                elapsed = round(time.time() - started, 1)
                print({"seen": idx, "written": written, "elapsed_sec": elapsed, "modes": modes}, flush=True)

    print(
        {
            "done": True,
            "rows": len(rows),
            "written": written,
            "elapsed_sec": round(time.time() - started, 1),
            "modes": modes,
            "output": str(args.output_jsonl),
        },
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)

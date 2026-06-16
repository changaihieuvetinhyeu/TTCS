import time

from app.config import settings
from app.db import get_conn
from app.graph_retrieve import retrieve_graph_evidence
from app.query_router import route_query
from app.reranker import rerank
from app.retrieve_common import new_trace_id
from app.retrieve_hybrid import retrieve_hybrid


def _has_retrievable_chunks(language: str | None) -> bool:
    clauses = [
        "d.status = 'approved'",
        "(d.effective_date IS NULL OR d.effective_date <= CURRENT_DATE)",
        "(d.expires_at IS NULL OR d.expires_at >= CURRENT_DATE)",
    ]
    params: list[str] = []
    if language:
        clauses.append("(d.language = %s OR d.language IS NULL)")
        params.append(language)

    sql = f"""
    SELECT EXISTS (
        SELECT 1
        FROM chunks c
        JOIN document_versions dv ON dv.id = c.document_version_id
        JOIN documents d ON d.id = dv.document_id
        WHERE {' AND '.join(clauses)}
        LIMIT 1
    )
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return bool(cur.fetchone()[0])


def merge_candidates(
    hybrid_results: list[dict], graph_chunks: list[dict]
) -> list[dict]:
    merged = {}
    order = []

    for item in hybrid_results:
        key = item["chunk_id"]
        if key not in merged:
            merged[key] = dict(item)
            order.append(key)

    for item in graph_chunks:
        key = item["chunk_id"]
        if key not in merged:
            merged[key] = dict(item)
            merged[key]["graph_boost"] = 1.0
            order.append(key)
        else:
            merged[key]["graph_boost"] = 1.0
            merged[key]["source"] = "dense+graph"

    return [merged[k] for k in order]


def retrieve_graph_augmented(
    query: str, top_k: int, category: str | None, language: str | None
):
    trace_id = new_trace_id()
    started = time.perf_counter()

    if not _has_retrievable_chunks(language):
        return {
            "trace_id": trace_id,
            "query": query,
            "top_k": top_k,
            "results": [],
            "graph": None,
            "retrieval_meta": {
                "strategy": "empty_knowledge_base",
                "router_mode": "skipped_empty_kb",
                "matched_entities": [],
                "graph_hit_count": 0,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "embed_model": settings.EMBED_MODEL,
                "rerank_model": settings.RERANK_MODEL if settings.ENABLE_RERANK else None,
            },
        }

    route = route_query(query)

    hybrid_payload = retrieve_hybrid(
        query=query,
        top_k=max(top_k, settings.RERANK_TOP_N),
        category=category,
        language=language,
    )

    if route["mode"] == "hybrid_only":
        payload = dict(hybrid_payload)
        payload["trace_id"] = trace_id
        payload["retrieval_meta"]["router_mode"] = "hybrid_only"
        payload["retrieval_meta"]["matched_entities"] = []
        payload["retrieval_meta"]["graph_hit_count"] = 0
        return payload

    graph_payload = retrieve_graph_evidence(route["matched_entities"])
    merged_candidates = merge_candidates(
        hybrid_results=hybrid_payload["results"],
        graph_chunks=graph_payload["evidence_chunks"],
    )

    if settings.ENABLE_RERANK:
        final_results = rerank(
            query=query,
            candidates=merged_candidates[: max(settings.RERANK_TOP_N * 4, 10)],
            top_k=top_k,
        )
        strategy = "hybrid_graph_rerank"
    else:
        final_results = merged_candidates[:top_k]
        strategy = "hybrid_graph"

    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    return {
        "trace_id": trace_id,
        "query": query,
        "top_k": top_k,
        "results": final_results,
        "graph": {
            "matched_entities": route["matched_entities"],
            "graph_hits": graph_payload["graph_hits"],
        },
        "retrieval_meta": {
            "strategy": strategy,
            "router_mode": "graph_augmented",
            "matched_entities": route["matched_entities"],
            "graph_hit_count": len(graph_payload["graph_hits"]),
            "latency_ms": latency_ms,
            "embed_model": hybrid_payload["retrieval_meta"].get("embed_model"),
            "rerank_model": hybrid_payload["retrieval_meta"].get("rerank_model"),
            "dense_top_n": hybrid_payload["retrieval_meta"].get("dense_top_n"),
            "sparse_top_n": hybrid_payload["retrieval_meta"].get("sparse_top_n"),
        },
    }

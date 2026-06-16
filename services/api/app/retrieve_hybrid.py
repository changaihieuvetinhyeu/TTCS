import time

from app.config import settings
from app.reranker import rerank
from app.retrieve_common import get_embed_model, new_trace_id, rrf_fuse
from app.retrieve_dense import retrieve_dense
from app.retrieve_logging import log_event
from app.retrieve_sparse import retrieve_sparse


def retrieve_hybrid(query: str, top_k: int, category: str | None, language: str | None):
    trace_id = new_trace_id()
    t0 = time.perf_counter()

    log_event("retrieve_start", trace_id=trace_id, query=query, top_k=top_k)

    embed_model = get_embed_model()

    t1 = time.perf_counter()
    query_vec = embed_model.encode([query], normalize_embeddings=True)[0].tolist()
    embed_ms = round((time.perf_counter() - t1) * 1000, 2)
    log_event("retrieve_embed_done", trace_id=trace_id, elapsed_ms=embed_ms)

    t2 = time.perf_counter()
    dense = retrieve_dense(query_vec, settings.DENSE_CANDIDATES, category, language)
    dense_ms = round((time.perf_counter() - t2) * 1000, 2)
    log_event(
        "retrieve_dense_done", trace_id=trace_id, elapsed_ms=dense_ms, count=len(dense)
    )

    t3 = time.perf_counter()
    sparse = retrieve_sparse(query, settings.SPARSE_CANDIDATES, category, language)
    sparse_ms = round((time.perf_counter() - t3) * 1000, 2)
    log_event(
        "retrieve_sparse_done",
        trace_id=trace_id,
        elapsed_ms=sparse_ms,
        count=len(sparse),
    )

    t4 = time.perf_counter()
    fused = rrf_fuse(dense, sparse)
    fusion_ms = round((time.perf_counter() - t4) * 1000, 2)
    log_event(
        "retrieve_fusion_done",
        trace_id=trace_id,
        elapsed_ms=fusion_ms,
        count=len(fused),
    )

    rerank_ms = 0.0
    if settings.ENABLE_RERANK:
        pool = fused[: max(settings.RERANK_TOP_N * 4, 10)]
        t5 = time.perf_counter()
        final_results = rerank(query, pool, top_k=top_k)
        rerank_ms = round((time.perf_counter() - t5) * 1000, 2)
        strategy = "hybrid_rrf_rerank"
        log_event(
            "retrieve_rerank_done",
            trace_id=trace_id,
            elapsed_ms=rerank_ms,
            count=len(final_results),
        )
    else:
        final_results = fused[:top_k]
        strategy = "hybrid_rrf"

    total_ms = round((time.perf_counter() - t0) * 1000, 2)
    log_event(
        "retrieve_done",
        trace_id=trace_id,
        strategy=strategy,
        total_ms=total_ms,
        top_titles=[r["title"] for r in final_results[:3]],
    )

    return {
        "trace_id": trace_id,
        "query": query,
        "top_k": top_k,
        "results": final_results,
        "retrieval_meta": {
            "strategy": strategy,
            "latency_ms": total_ms,
            "embed_ms": embed_ms,
            "dense_ms": dense_ms,
            "sparse_ms": sparse_ms,
            "fusion_ms": fusion_ms,
            "rerank_ms": rerank_ms,
            "embed_model": settings.EMBED_MODEL,
            "rerank_model": settings.RERANK_MODEL if settings.ENABLE_RERANK else None,
        },
    }

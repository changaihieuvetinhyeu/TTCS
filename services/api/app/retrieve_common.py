import time
import uuid
from collections import defaultdict

from sentence_transformers import SentenceTransformer

from app.config import settings
from app.retrieve_logging import log_event

_embed_model = None


def load_embed_model():
    global _embed_model
    if _embed_model is None:
        t0 = time.perf_counter()
        log_event("embed_load_start", model=settings.EMBED_MODEL)

        _embed_model = SentenceTransformer(settings.EMBED_MODEL)

        log_event(
            "embed_load_done",
            model=settings.EMBED_MODEL,
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
        )
    return _embed_model


def get_embed_model():
    return load_embed_model()


def warmup_embed_model():
    model = load_embed_model()

    t0 = time.perf_counter()
    log_event("embed_warmup_start", model=settings.EMBED_MODEL)

    _ = model.encode(["warmup"], normalize_embeddings=True)

    log_event(
        "embed_warmup_done",
        model=settings.EMBED_MODEL,
        elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
    )


def build_document_filters(category: str | None, language: str | None):
    clauses = [
        "d.status = 'approved'",
        "(d.effective_date IS NULL OR d.effective_date <= CURRENT_DATE)",
        "(d.expires_at IS NULL OR d.expires_at >= CURRENT_DATE)",
    ]
    params = []

    if category:
        clauses.append("d.category = %s")
        params.append(category)

    if language:
        clauses.append("d.language = %s")
        params.append(language)

    return clauses, params


def map_dense_row(row):
    return {
        "chunk_id": row[0],
        "title": row[1],
        "category": row[2],
        "section_title": row[3],
        "content": row[4],
        "document_id": row[5],
        "version_id": row[6],
        "dense_score": float(row[7]),
        "source": "dense",
    }


def map_sparse_row(row):
    return {
        "chunk_id": row[0],
        "title": row[1],
        "category": row[2],
        "section_title": row[3],
        "content": row[4],
        "document_id": row[5],
        "version_id": row[6],
        "sparse_score": float(row[7]),
        "source": "sparse",
    }


def rrf_fuse(dense_results, sparse_results, k: int = 60):
    scores = defaultdict(float)
    merged = {}

    for rank, item in enumerate(dense_results, start=1):
        key = item["chunk_id"]
        scores[key] += 1.0 / (k + rank)
        merged.setdefault(key, {}).update(item)

    for rank, item in enumerate(sparse_results, start=1):
        key = item["chunk_id"]
        scores[key] += 1.0 / (k + rank)
        merged.setdefault(key, {}).update(item)

    fused = []
    for key, score in scores.items():
        item = dict(merged[key])
        item["fusion_score"] = float(score)
        fused.append(item)

    fused.sort(key=lambda x: x["fusion_score"], reverse=True)
    return fused


def new_trace_id():
    return str(uuid.uuid4())

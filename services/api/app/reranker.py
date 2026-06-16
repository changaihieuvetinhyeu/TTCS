from sentence_transformers import CrossEncoder

from app.config import settings
from app.retrieve_logging import log_event

_model = None


def load_reranker():
    global _model
    if _model is None:
        log_event("reranker_load_start", model=settings.RERANK_MODEL)
        _model = CrossEncoder(settings.RERANK_MODEL, device="cpu")
        log_event("reranker_load_done", model=settings.RERANK_MODEL)
    return _model


def get_reranker():
    return load_reranker()


def build_rerank_passage(candidate: dict) -> str:
    title = candidate.get("title") or ""
    section_title = candidate.get("section_title") or ""
    category = candidate.get("category") or ""
    content = candidate.get("content") or ""

    return (
        f"Tiêu đề: {title}\n"
        f"Mục: {section_title}\n"
        f"Danh mục: {category}\n"
        f"Nội dung: {content}"
    ).strip()


def rerank(query: str, candidates: list[dict], top_k: int = 5):
    if not candidates:
        log_event("reranker_skip_empty_candidates")
        return []

    model = get_reranker()

    pairs = [[query, build_rerank_passage(c)] for c in candidates]
    log_event("reranker_predict_start", candidates=len(candidates), top_k=top_k)

    scores = model.predict(pairs)

    rescored = []
    for c, s in zip(candidates, scores):
        item = dict(c)
        item["rerank_score"] = float(s)
        rescored.append(item)

    rescored.sort(key=lambda x: x["rerank_score"], reverse=True)

    log_event(
        "reranker_predict_done",
        candidates=len(candidates),
        top_k=top_k,
        top_titles=[r["title"] for r in rescored[:3]],
    )

    return rescored[:top_k]

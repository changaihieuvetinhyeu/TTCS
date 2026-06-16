from __future__ import annotations

import math
from typing import Any

from sentence_transformers import CrossEncoder


class Reranker:
    def __init__(self, model_name: str | None) -> None:
        self.model_name = (model_name or "").strip()
        self.model = CrossEncoder(self.model_name) if self.model_name else None

    @property
    def enabled(self) -> bool:
        return self.model is not None

    def rerank(
        self, query: str, rows: list[dict[str, Any]], top_k: int
    ) -> list[dict[str, Any]]:
        if not self.enabled or not rows:
            return rows[:top_k]

        pairs = []
        for row in rows:
            pairs.append(
                [
                    query,
                    (
                        f"title: {row.get('title') or ''}\n"
                        f"section: {row.get('section_title') or 'General'}\n"
                        f"category: {row.get('category') or ''}\n"
                        f"content: {row.get('content') or ''}"
                    ),
                ]
            )

        raw_scores = self.model.predict(pairs)
        reranked = []
        for row, raw_score in zip(rows, raw_scores):
            logistic_score = 1.0 / (1.0 + math.exp(-float(raw_score)))
            updated = dict(row)
            updated["rerank_score"] = logistic_score
            updated["score"] = float(updated.get("score") or 0.0) + (
                logistic_score * 1.25
            )
            reranked.append(updated)

        reranked.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return reranked[:top_k]

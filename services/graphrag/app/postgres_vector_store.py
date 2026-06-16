from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.semantic_models import IntentRouterResult


def _build_filters(routed: IntentRouterResult) -> tuple[list[str], list[Any]]:
    clauses = [
        "d.status = 'approved'",
        "(d.effective_date IS NULL OR d.effective_date <= CURRENT_DATE)",
        "(d.expires_at IS NULL OR d.expires_at >= CURRENT_DATE)",
        "COALESCE(c.is_low_value, false) = false",
    ]
    params: list[Any] = []

    if routed.canonical_entities:
        clauses.append(
            "("
            " lower(coalesce(c.medical_topic, '')) = ANY(%s)"
            " OR lower(coalesce(d.title, '')) = ANY(%s)"
            ")"
        )
        normalized_entities = [entity.lower() for entity in routed.canonical_entities]
        params.extend([normalized_entities, normalized_entities])

    if routed.target_section_types:
        clauses.append("coalesce(c.section_type, '') = ANY(%s)")
        params.append(
            [section_type.value for section_type in routed.target_section_types]
        )

    return clauses, params


class PostgresVectorStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def retrieve(
        self,
        *,
        embedding: list[float],
        routed: IntentRouterResult,
        top_k: int,
        candidate_multiplier: int,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        candidate_count = max(top_k * candidate_multiplier, top_k)
        clauses, params = _build_filters(routed)

        sql = f"""
        SELECT
            c.id AS chunk_id,
            d.title,
            d.category,
            c.heading AS section_title,
            c.content,
            d.id AS document_id,
            dv.id AS version_id,
            c.section_type,
            c.medical_topic,
            c.is_low_value,
            1 - (c.embedding <=> %s::vector) AS score
        FROM chunks c
        JOIN document_versions dv ON dv.id = c.document_version_id
        JOIN documents d ON d.id = dv.document_id
        WHERE {' AND '.join(clauses)}
          AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> %s::vector
        LIMIT %s
        """
        query_params = [embedding] + params + [embedding, candidate_count]

        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, query_params)
                rows = [dict(row) for row in cur.fetchall()]

        retrieval_meta = {
            "topic_terms": routed.entities,
            "canonical_entities": routed.canonical_entities,
            "intent": routed.intent.value,
            "target_section_types": [
                section.value for section in routed.target_section_types
            ],
            "strict_topic_filter": bool(routed.canonical_entities),
            "topic_document_ids": sorted({int(row["document_id"]) for row in rows}),
        }
        return rows, retrieval_meta

from app.db import get_conn
from app.retrieve_common import build_document_filters, map_sparse_row


def retrieve_sparse(query: str, top_k: int, category: str | None, language: str | None):
    filter_clauses, filter_params = build_document_filters(category, language)

    sql = f"""
    SELECT
        c.id,
        d.title,
        d.category,
        c.section_title,
        c.content,
        d.id AS document_id,
        dv.id AS version_id,
        ts_rank_cd(c.search_tsv, websearch_to_tsquery('simple', %s)) AS score
    FROM chunks c
    JOIN document_versions dv ON dv.id = c.document_version_id
    JOIN documents d ON d.id = dv.document_id
    WHERE {' AND '.join(filter_clauses)}
      AND c.search_tsv @@ websearch_to_tsquery('simple', %s)
    ORDER BY score DESC
    LIMIT %s
    """

    params = [query] + filter_params + [query, top_k]

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    return [map_sparse_row(row) for row in rows]

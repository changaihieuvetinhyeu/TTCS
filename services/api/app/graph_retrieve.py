from app.db import get_conn


def get_graph_neighbors(normalized_name: str, limit: int = 20):
    sql = """
    SELECT
        e1.id AS source_entity_id,
        e1.name AS source_name,
        e1.entity_type AS source_type,
        e1.normalized_name AS source_normalized_name,
        r.relation_type,
        e2.id AS target_entity_id,
        e2.name AS target_name,
        e2.entity_type AS target_type,
        e2.normalized_name AS target_normalized_name,
        r.evidence_chunk_id
    FROM relations r
    JOIN entities e1 ON e1.id = r.source_entity_id
    JOIN entities e2 ON e2.id = r.target_entity_id
    WHERE e1.normalized_name = %s
    ORDER BY r.id DESC
    LIMIT %s
    """

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (normalized_name.lower(), limit))
            rows = cur.fetchall()

    return [
        {
            "source_entity_id": row[0],
            "source_name": row[1],
            "source_type": row[2],
            "source_normalized_name": row[3],
            "relation_type": row[4],
            "target_entity_id": row[5],
            "target_name": row[6],
            "target_type": row[7],
            "target_normalized_name": row[8],
            "evidence_chunk_id": row[9],
        }
        for row in rows
    ]


def fetch_chunks_by_ids(chunk_ids: list[int]):
    if not chunk_ids:
        return []

    sql = """
    SELECT
        c.id,
        d.title,
        d.category,
        c.section_title,
        c.content,
        d.id AS document_id,
        dv.id AS version_id
    FROM chunks c
    JOIN document_versions dv ON dv.id = c.document_version_id
    JOIN documents d ON d.id = dv.document_id
    WHERE c.id = ANY(%s)
      AND d.status = 'approved'
      AND (d.effective_date IS NULL OR d.effective_date <= CURRENT_DATE)
      AND (d.expires_at IS NULL OR d.expires_at >= CURRENT_DATE)
    """

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (chunk_ids,))
            rows = cur.fetchall()

    return [
        {
            "chunk_id": row[0],
            "title": row[1],
            "category": row[2],
            "section_title": row[3],
            "content": row[4],
            "document_id": row[5],
            "version_id": row[6],
            "source": "graph",
        }
        for row in rows
    ]


def retrieve_graph_evidence(matched_entities: list[dict], per_entity_limit: int = 10):
    graph_hits = []
    evidence_chunk_ids = []

    for entity in matched_entities:
        neighbors = get_graph_neighbors(
            entity["normalized_name"], limit=per_entity_limit
        )
        graph_hits.extend(neighbors)
        for n in neighbors:
            if n["evidence_chunk_id"] is not None:
                evidence_chunk_ids.append(n["evidence_chunk_id"])

    # dedupe preserve order
    seen = set()
    unique_chunk_ids = []
    for cid in evidence_chunk_ids:
        if cid not in seen:
            seen.add(cid)
            unique_chunk_ids.append(cid)

    evidence_chunks = fetch_chunks_by_ids(unique_chunk_ids)

    return {
        "graph_hits": graph_hits,
        "evidence_chunks": evidence_chunks,
    }

from app.db import get_conn


def search_entities(query: str, limit: int = 10):
    sql = """
    SELECT id, name, entity_type, normalized_name
    FROM entities
    WHERE normalized_name ILIKE %s
    ORDER BY entity_type, name
    LIMIT %s
    """

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (f"%{query.lower()}%", limit))
            rows = cur.fetchall()

    return [
        {
            "entity_id": row[0],
            "name": row[1],
            "entity_type": row[2],
            "normalized_name": row[3],
        }
        for row in rows
    ]


def get_neighbors(entity_name: str, limit: int = 20):
    sql = """
    SELECT
        e1.name AS source_name,
        e1.entity_type AS source_type,
        r.relation_type,
        e2.name AS target_name,
        e2.entity_type AS target_type,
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
            cur.execute(sql, (entity_name.lower(), limit))
            rows = cur.fetchall()

    return [
        {
            "source_name": row[0],
            "source_type": row[1],
            "relation_type": row[2],
            "target_name": row[3],
            "target_type": row[4],
            "evidence_chunk_id": row[5],
        }
        for row in rows
    ]

from app.db import get_conn

GRAPH_HINT_TERMS = [
    "thuốc",
    "xét nghiệm",
    "nhịn ăn",
    "uống nước",
    "chuẩn bị",
    "chống chỉ định",
    "có được",
    "lưu ý",
    "trước khi",
    "sau khi",
    "đồng thời",
    "bao lâu",
    "khác nhau",
]


def is_graph_worthy_query(query: str) -> bool:
    q = f" {query.lower().strip()} "
    relation_markers = [
        " và ",
        " hoặc ",
        " nếu ",
        " trước khi ",
        " sau khi ",
        " đồng thời ",
        " có cần ",
        " có được ",
        " lưu ý ",
    ]
    return any(term in q for term in GRAPH_HINT_TERMS) or any(
        marker in q for marker in relation_markers
    )


def match_query_entities(query: str, limit: int = 5):
    sql = """
    SELECT id, name, entity_type, normalized_name
    FROM entities
    WHERE %s ILIKE '%%' || normalized_name || '%%'
       OR normalized_name ILIKE '%%' || %s || '%%'
    ORDER BY
        CASE
            WHEN %s ILIKE '%%' || normalized_name || '%%' THEN 0
            ELSE 1
        END,
        CASE
            WHEN entity_type IN ('test', 'service', 'preparation', 'hydration', 'medication') THEN 0
            ELSE 1
        END,
        length(normalized_name) DESC
    LIMIT %s
    """

    q = query.lower()

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (q, q, q, limit))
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

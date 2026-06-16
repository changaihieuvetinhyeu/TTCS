from app.graph_query import is_graph_worthy_query, match_query_entities


def route_query(query: str):
    graph_worthy = is_graph_worthy_query(query)
    matched_entities = match_query_entities(query) if graph_worthy else []

    if graph_worthy and matched_entities:
        return {
            "mode": "graph_augmented",
            "matched_entities": matched_entities,
        }

    return {
        "mode": "hybrid_only",
        "matched_entities": [],
    }

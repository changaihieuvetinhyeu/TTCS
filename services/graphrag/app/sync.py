from __future__ import annotations

import logging

from app.config import settings
from app.neo4j_store import Neo4jGraphStore, parse_csv_list

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger(__name__)


def main() -> None:
    store = Neo4jGraphStore(
        uri=settings.NEO4J_URI,
        username=settings.NEO4J_USERNAME,
        password=settings.NEO4J_PASSWORD,
        database=settings.NEO4J_DATABASE,
    )
    try:
        store.ensure_schema()
        if settings.GRAPHRAG_SYNC_WIPE:
            logger.info("Wiping Neo4j graph before KG import")
            store.wipe()
            store.ensure_schema()

        summary = store.import_core_kg(
            csv_path=settings.KG_CSV_PATH,
            batch_size=settings.KG_IMPORT_BATCH_SIZE,
            allowed_entity_types=parse_csv_list(
                settings.KG_IMPORT_ALLOWED_ENTITY_TYPES
            ),
            allowed_relations=parse_csv_list(settings.KG_IMPORT_ALLOWED_RELATIONS),
        )
        logger.info("Neo4j core KG import complete: %s", summary)
    finally:
        store.close()


if __name__ == "__main__":
    main()

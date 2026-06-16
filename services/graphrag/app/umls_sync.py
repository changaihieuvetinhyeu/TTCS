from __future__ import annotations

import logging

from app.config import settings
from app.neo4j_store import Neo4jGraphStore, parse_csv_list
from app.umls_importer import UmlsFullImporter

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger(__name__)


def main() -> None:
    if not settings.UMLS_SOURCE_DIR:
        raise RuntimeError("UMLS_SOURCE_DIR is not set")

    store = Neo4jGraphStore(
        uri=settings.NEO4J_URI,
        username=settings.NEO4J_USERNAME,
        password=settings.NEO4J_PASSWORD,
        database=settings.NEO4J_DATABASE,
    )
    importer = UmlsFullImporter(
        store=store,
        source_dir=settings.UMLS_SOURCE_DIR,
        batch_size=settings.UMLS_IMPORT_BATCH_SIZE,
        allowed_langs=parse_csv_list(settings.UMLS_IMPORT_LANGS),
        allowed_sabs=parse_csv_list(settings.UMLS_IMPORT_ALLOWED_SABS),
        allowed_relations=parse_csv_list(settings.UMLS_IMPORT_ALLOWED_RELATIONS),
        allowed_suppress=parse_csv_list(settings.UMLS_IMPORT_ALLOWED_SUPPRESS),
        skip_self_relations=settings.UMLS_IMPORT_SKIP_SELF_RELATIONS,
        include_definitions=settings.UMLS_IMPORT_INCLUDE_DEFINITIONS,
        progress_every=settings.UMLS_IMPORT_PROGRESS_EVERY,
    )
    try:
        store.ensure_umls_schema()
        if settings.UMLS_SYNC_WIPE:
            logger.info("Wiping Neo4j UMLS graph before import")
            store.wipe()
            store.ensure_umls_schema()

        summary = importer.import_all()
        logger.info("Neo4j UMLS import complete: %s", summary)
    finally:
        store.close()


if __name__ == "__main__":
    main()

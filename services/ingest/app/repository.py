from __future__ import annotations

import hashlib

import psycopg
from psycopg.types.json import Jsonb

from app.parser import ParsedDocument
from app.semantic_models import SemanticChunk

INGEST_ADVISORY_LOCK_KEY = 84202117


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class IngestRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def try_acquire_ingest_lock(self) -> bool:
        with self.conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (INGEST_ADVISORY_LOCK_KEY,))
            row = cur.fetchone()
            return bool(row and row[0])

    def release_ingest_lock(self) -> None:
        with self.conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", (INGEST_ADVISORY_LOCK_KEY,))

    def create_ingest_run(self, files_seen: int) -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ingest_runs (status, files_seen)
                VALUES ('running', %s)
                RETURNING id
                """,
                (files_seen,),
            )
            return cur.fetchone()[0]

    def mark_ingest_success(
        self,
        run_id: int,
        files_ingested: int,
        files_skipped: int,
        chunks_written: int,
    ) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ingest_runs
                SET status = 'success',
                    finished_at = NOW(),
                    files_ingested = %s,
                    files_skipped = %s,
                    chunks_written = %s
                WHERE id = %s
                """,
                (files_ingested, files_skipped, chunks_written, run_id),
            )

    def mark_ingest_failed(
        self,
        run_id: int,
        files_ingested: int,
        files_skipped: int,
        chunks_written: int,
        error_message: str,
    ) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ingest_runs
                SET status = 'failed',
                    finished_at = NOW(),
                    files_ingested = %s,
                    files_skipped = %s,
                    chunks_written = %s,
                    error_message = %s
                WHERE id = %s
                """,
                (files_ingested, files_skipped, chunks_written, error_message, run_id),
            )

    def upsert_document(self, doc: ParsedDocument) -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO documents
                (doc_key, title, source, category, owner, language, status, approved_by, effective_date, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (doc_key) DO UPDATE SET
                    title = EXCLUDED.title,
                    source = EXCLUDED.source,
                    category = EXCLUDED.category,
                    owner = EXCLUDED.owner,
                    language = EXCLUDED.language,
                    status = EXCLUDED.status,
                    approved_by = EXCLUDED.approved_by,
                    effective_date = EXCLUDED.effective_date,
                    expires_at = EXCLUDED.expires_at
                RETURNING id
                """,
                (
                    doc.doc_key,
                    doc.title,
                    doc.source,
                    doc.category,
                    doc.owner,
                    doc.language,
                    doc.status,
                    doc.approved_by,
                    doc.effective_date,
                    doc.expires_at,
                ),
            )
            return cur.fetchone()[0]

    def get_existing_version_id(
        self, document_id: int, content_hash: str
    ) -> int | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM document_versions
                WHERE document_id = %s AND content_hash = %s
                """,
                (document_id, content_hash),
            )
            row = cur.fetchone()
            return row[0] if row else None

    def get_next_version_no(self, document_id: int) -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(MAX(version_no), 0)
                FROM document_versions
                WHERE document_id = %s
                """,
                (document_id,),
            )
            return cur.fetchone()[0] + 1

    def insert_document_version(
        self,
        document_id: int,
        version_no: int,
        content_hash: str,
        content: str,
        metadata: dict,
    ) -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO document_versions
                (document_id, version_no, content_hash, content, metadata)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    document_id,
                    version_no,
                    content_hash,
                    content,
                    Jsonb(metadata),
                ),
            )
            return cur.fetchone()[0]

    def insert_chunks(
        self,
        document_version_id: int,
        doc_title: str,
        doc_category: str | None,
        chunks: list[SemanticChunk],
        embeddings: list[list[float]],
    ) -> list[dict]:
        inserted = []
        with self.conn.cursor() as cur:
            for idx, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
                safe_section_title = chunk.heading or ""
                safe_category = doc_category or ""
                chunk_text = chunk.chunk_text

                cur.execute(
                    """
                    INSERT INTO chunks
                    (
                        document_version_id,
                        chunk_index,
                        section_title,
                        heading,
                        section_type,
                        medical_topic,
                        keywords,
                        is_low_value,
                        page_start,
                        page_end,
                        provenance,
                        content,
                        token_count,
                        embedding,
                        content_tsv,
                        search_tsv
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        to_tsvector('simple', %s),
                        setweight(to_tsvector('simple', %s), 'A') ||
                        setweight(to_tsvector('simple', %s), 'A') ||
                        setweight(to_tsvector('simple', %s), 'B') ||
                        setweight(to_tsvector('simple', %s), 'C')
                    )
                    RETURNING id
                    """,
                    (
                        document_version_id,
                        idx,
                        chunk.heading,
                        chunk.heading,
                        chunk.section_type.value,
                        chunk.medical_topic,
                        Jsonb(chunk.keywords),
                        chunk.section_type.value
                        in {"administrative", "abbreviation", "reference", "appendix"},
                        chunk.page_start,
                        chunk.page_end,
                        Jsonb(
                            {
                                "heading": chunk.heading,
                                "section_type": chunk.section_type.value,
                                "medical_topic": chunk.medical_topic,
                            }
                        ),
                        chunk_text,
                        len(chunk_text.split()),
                        embedding,
                        chunk_text,
                        doc_title,
                        safe_section_title,
                        safe_category,
                        chunk_text,
                    ),
                )
                chunk_id = cur.fetchone()[0]
                inserted.append(
                    {
                        "chunk_id": chunk_id,
                        "section_title": chunk.heading,
                        "content": chunk_text,
                        "section_type": chunk.section_type.value,
                        "medical_topic": chunk.medical_topic,
                    }
                )

        return inserted

    def upsert_entity(self, name: str, entity_type: str, normalized_name: str) -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO entities (name, entity_type, normalized_name)
                VALUES (%s, %s, %s)
                ON CONFLICT (normalized_name, entity_type)
                DO UPDATE SET name = EXCLUDED.name
                RETURNING id
                """,
                (name, entity_type, normalized_name),
            )
            return cur.fetchone()[0]

    def link_chunk_entity(self, chunk_id: int, entity_id: int) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chunk_entities (chunk_id, entity_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (chunk_id, entity_id),
            )

    def insert_relation(
        self,
        source_entity_id: int,
        target_entity_id: int,
        relation_type: str,
        evidence_chunk_id: int | None,
    ) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO relations
                (source_entity_id, target_entity_id, relation_type, evidence_chunk_id)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (source_entity_id, target_entity_id, relation_type, evidence_chunk_id)
                DO NOTHING
                """,
                (source_entity_id, target_entity_id, relation_type, evidence_chunk_id),
            )

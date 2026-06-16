from __future__ import annotations

import logging
import re
from pathlib import Path

import psycopg
from tqdm import tqdm

from app.config import settings
from app.embedder import Embedder
from app.llm_client import LLMJsonClient
from app.metadata_inference import MetadataInferencer
from app.parser import parse_document, write_generated_metadata
from app.progress_reporter import ProgressReporter
from app.repository import IngestRepository, sha256_text
from app.semantic_chunker import SemanticChunker
from app.semantic_graph_extractor import SemanticGraphExtractor
from app.semantic_models import DocumentSemanticParse, EntityType, SemanticTriplet

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def _normalize_entity_name(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _upsert_triplets(
    repo: IngestRepository,
    triplets: list[SemanticTriplet],
    chunk_id: int,
) -> tuple[int, int]:
    entity_links = 0
    relation_links = 0
    for triplet in triplets:
        if not triplet.source or not triplet.target:
            continue
        source_id = repo.upsert_entity(
            name=triplet.source,
            entity_type=triplet.source_type.value,
            normalized_name=_normalize_entity_name(triplet.source),
        )
        target_id = repo.upsert_entity(
            name=triplet.target,
            entity_type=triplet.target_type.value,
            normalized_name=_normalize_entity_name(triplet.target),
        )
        repo.link_chunk_entity(chunk_id, source_id)
        repo.link_chunk_entity(chunk_id, target_id)
        repo.insert_relation(
            source_entity_id=source_id,
            target_entity_id=target_id,
            relation_type=triplet.relation.value,
            evidence_chunk_id=chunk_id,
        )
        entity_links += 2
        relation_links += 1
    return entity_links, relation_links


def run() -> None:
    kb_dir = Path(settings.KB_DIR)
    files = sorted(
        path
        for path in kb_dir.glob(settings.KB_GLOB)
        if path.is_file()
        and ".meta." not in path.name
        and path.suffix.lower()
        in {".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".docx"}
    )

    if not kb_dir.exists():
        raise FileNotFoundError(f"KB_DIR does not exist: {kb_dir}")

    logger.info("Found %d candidate documents in %s", len(files), kb_dir)

    embedder = Embedder(settings.EMBED_MODEL)
    llm_client = LLMJsonClient(
        provider=settings.INGEST_LLM_PROVIDER,
        enabled=True,
        llm_base_url=settings.LLM_BASE_URL,
        llm_api_key=settings.LLM_API_KEY,
        llm_model=settings.LLM_MODEL,
        gemini_base_url=settings.GEMINI_BASE_URL,
        gemini_api_key=settings.GEMINI_API_KEY,
        gemini_model=settings.GEMINI_MODEL,
    )
    metadata_inferencer = MetadataInferencer(llm_client)
    semantic_chunker = SemanticChunker(
        llm_client=llm_client,
        max_output_tokens=settings.GEMINI_SEMANTIC_CHUNK_MAX_OUTPUT_TOKENS,
    )
    graph_extractor = SemanticGraphExtractor(
        llm_client=llm_client,
        max_output_tokens=settings.GEMINI_TRIPLET_MAX_OUTPUT_TOKENS,
    )

    with psycopg.connect(settings.DATABASE_URL) as conn:
        repo = IngestRepository(conn)
        if not repo.try_acquire_ingest_lock():
            logger.warning(
                "Another ingest job is already running. Exiting without starting a new run."
            )
            return

        run_id = repo.create_ingest_run(files_seen=len(files))
        conn.commit()
        progress = ProgressReporter(settings.INGEST_PROGRESS_REPORT_PATH, run_id)

        files_ingested = 0
        files_skipped = 0
        chunks_written = 0
        files_failed = 0

        try:
            progress_bar = tqdm(files, desc="Ingest files", unit="file")
            for idx, path in enumerate(progress_bar, start=1):
                progress_bar.set_postfix_str(path.name[:48])
                try:
                    logger.info("START file=%s index=%s/%s", path.name, idx, len(files))
                    progress.write(
                        index=idx,
                        total_files=len(files),
                        filename=path.name,
                        status="started",
                    )

                    parsed = parse_document(
                        path,
                        only_approved=settings.ONLY_APPROVED,
                        auto_metadata_mode=settings.AUTO_METADATA_MODE,
                        llm_client=llm_client,
                        gemini_document_first=settings.GEMINI_DOCUMENT_FIRST,
                        gemini_document_parse_max_output_tokens=settings.GEMINI_DOCUMENT_PARSE_MAX_OUTPUT_TOKENS,
                        gemini_document_metadata_max_output_tokens=settings.GEMINI_DOCUMENT_METADATA_MAX_OUTPUT_TOKENS,
                        gemini_document_text_max_output_tokens=settings.GEMINI_DOCUMENT_TEXT_MAX_OUTPUT_TOKENS,
                        pdf_min_text_chars=settings.GEMINI_PDF_MIN_TEXT_CHARS,
                        pdf_extract_max_tokens=settings.GEMINI_PDF_EXTRACT_MAX_OUTPUT_TOKENS,
                        enable_pdf_fallback=settings.GEMINI_PDF_TEXT_FALLBACK,
                    )
                    if parsed is None:
                        logger.info(
                            "SKIP file=%s reason=no_usable_content_or_policy", path.name
                        )
                        files_skipped += 1
                        progress.write(
                            index=idx,
                            total_files=len(files),
                            filename=path.name,
                            status="skipped",
                            reason="no_usable_content_or_policy",
                        )
                        continue

                    logger.info(
                        "PARSE done file=%s mode=%s chars=%s status=%s",
                        path.name,
                        parsed.extraction_mode,
                        len(parsed.content),
                        parsed.status,
                    )

                    parsed = metadata_inferencer.enrich(parsed)
                    logger.info(
                        "METADATA done file=%s doc_key=%s category=%s owner=%s auto=%s",
                        path.name,
                        parsed.doc_key,
                        parsed.category,
                        parsed.owner,
                        parsed.auto_generated_metadata,
                    )

                    if (
                        parsed.auto_generated_metadata
                        and settings.AUTO_METADATA_WRITEBACK
                    ):
                        metadata_path = write_generated_metadata(
                            path, parsed.raw_metadata
                        )
                        logger.info(
                            "METADATA draft file=%s output=%s",
                            path.name,
                            metadata_path.name,
                        )

                    document_id = repo.upsert_document(parsed)
                    content_hash = sha256_text(parsed.content)
                    existing_version_id = repo.get_existing_version_id(
                        document_id, content_hash
                    )
                    if existing_version_id is not None:
                        logger.info(
                            "SKIP file=%s doc_key=%s reason=no_content_change",
                            path.name,
                            parsed.doc_key,
                        )
                        files_skipped += 1
                        progress.write(
                            index=idx,
                            total_files=len(files),
                            filename=path.name,
                            doc_key=parsed.doc_key,
                            status="skipped",
                            reason="no_content_change",
                            extraction_mode=parsed.extraction_mode,
                        )
                        conn.commit()
                        continue

                    version_no = repo.get_next_version_no(document_id)
                    semantic_doc = DocumentSemanticParse(
                        title=parsed.title,
                        source=parsed.source,
                        category=parsed.category,
                        owner=parsed.owner,
                        language=parsed.language,
                        status=parsed.status,
                        review_notes=parsed.raw_metadata.get("review_notes"),
                    )
                    semantic_chunks = semantic_chunker.chunk_document(
                        markdown=parsed.content,
                        document_metadata=semantic_doc,
                        file_label=path.name,
                    )

                    embeddings = embedder.embed_texts(
                        [chunk.chunk_text for chunk in semantic_chunks]
                    )
                    document_version_id = repo.insert_document_version(
                        document_id=document_id,
                        version_no=version_no,
                        content_hash=content_hash,
                        content=parsed.content,
                        metadata=parsed.raw_metadata,
                    )
                    inserted_chunks = repo.insert_chunks(
                        document_version_id=document_version_id,
                        doc_title=parsed.title,
                        doc_category=parsed.category,
                        chunks=semantic_chunks,
                        embeddings=embeddings,
                    )
                    logger.info(
                        "VERSION done file=%s doc_key=%s version=%s",
                        path.name,
                        parsed.doc_key,
                        version_no,
                    )
                    logger.info(
                        "CHUNK done file=%s doc_key=%s chunks=%s",
                        path.name,
                        parsed.doc_key,
                        len(inserted_chunks),
                    )
                    logger.info(
                        "EMBED done file=%s doc_key=%s chunks=%s",
                        path.name,
                        parsed.doc_key,
                        len(inserted_chunks),
                    )

                    entity_links = 0
                    relation_links = 0
                    for inserted_chunk, semantic_chunk in zip(
                        inserted_chunks, semantic_chunks
                    ):
                        triplet_batch = graph_extractor.extract_triplets(
                            chunk=semantic_chunk,
                            file_label=path.name,
                        )
                        linked_entities, linked_relations = _upsert_triplets(
                            repo,
                            triplet_batch.triplets,
                            inserted_chunk["chunk_id"],
                        )
                        entity_links += linked_entities
                        relation_links += linked_relations

                    written = len(inserted_chunks)
                    chunks_written += written
                    files_ingested += 1
                    conn.commit()

                    logger.info(
                        "GRAPH done file=%s doc_key=%s entity_links=%s relation_links=%s",
                        path.name,
                        parsed.doc_key,
                        entity_links,
                        relation_links,
                    )
                    logger.info(
                        "DONE file=%s doc_key=%s version=%s chunks=%s graph_status=done",
                        path.name,
                        parsed.doc_key,
                        version_no,
                        written,
                    )
                    progress.write(
                        index=idx,
                        total_files=len(files),
                        filename=path.name,
                        doc_key=parsed.doc_key,
                        status="done",
                        extraction_mode=parsed.extraction_mode,
                        version_no=version_no,
                        chunks=written,
                    )
                except Exception as file_exc:
                    conn.rollback()
                    files_failed += 1
                    logger.exception(
                        "FILE FAILED file=%s index=%s/%s", path.name, idx, len(files)
                    )
                    progress.write(
                        index=idx,
                        total_files=len(files),
                        filename=path.name,
                        status="failed",
                        reason=str(file_exc)[:300],
                    )

            repo.mark_ingest_success(
                run_id=run_id,
                files_ingested=files_ingested,
                files_skipped=files_skipped,
                chunks_written=chunks_written,
            )
            conn.commit()
            logger.info(
                "Ingest success run_id=%s files_ingested=%s files_skipped=%s files_failed=%s chunks_written=%s",
                run_id,
                files_ingested,
                files_skipped,
                files_failed,
                chunks_written,
            )
        except Exception as exc:
            conn.rollback()
            repo.mark_ingest_failed(
                run_id=run_id,
                files_ingested=files_ingested,
                files_skipped=files_skipped,
                chunks_written=chunks_written,
                error_message=str(exc)[:1000],
            )
            conn.commit()
            logger.exception("Ingest failed")
            raise
        finally:
            repo.release_ingest_lock()
            conn.commit()

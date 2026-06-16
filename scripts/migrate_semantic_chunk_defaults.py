#!/usr/bin/env python3
from __future__ import annotations

import os
import re

import psycopg


def infer_section_type(heading: str | None) -> str:
    normalized = re.sub(r"\s+", " ", (heading or "").strip().lower())
    if not normalized:
        return "introduction"
    if "điều trị" in normalized or "phác đồ" in normalized:
        return "treatment"
    if "liều" in normalized or "dosage" in normalized:
        return "dosage"
    if "chẩn đoán" in normalized:
        return "diagnosis"
    if "quyết định" in normalized or "mục lục" in normalized or "lời giới thiệu" in normalized:
        return "administrative"
    if "viết tắt" in normalized:
        return "abbreviation"
    if "tham khảo" in normalized:
        return "reference"
    return "introduction"


def main() -> None:
    database_url = os.environ["DATABASE_URL"]
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.id, c.section_title, d.title, d.language, d.status
                FROM chunks c
                JOIN document_versions dv ON dv.id = c.document_version_id
                JOIN documents d ON d.id = dv.document_id
                WHERE c.section_type IS NULL
                   OR c.medical_topic IS NULL
                   OR c.heading IS NULL
                """
            )
            rows = cur.fetchall()
            for chunk_id, section_title, title, language, status in rows:
                section_type = infer_section_type(section_title)
                is_low_value = section_type in {"administrative", "abbreviation", "reference", "appendix"}
                heading = section_title or "General"
                cur.execute(
                    """
                    UPDATE chunks
                    SET heading = COALESCE(heading, %s),
                        section_type = COALESCE(section_type, %s),
                        medical_topic = COALESCE(medical_topic, %s),
                        is_low_value = COALESCE(is_low_value, %s),
                        provenance = COALESCE(provenance, '{}'::jsonb) || jsonb_build_object(
                            'language', %s,
                            'status', %s
                        )
                    WHERE id = %s
                    """,
                    (heading, section_type, title, is_low_value, language or "vi", status or "approved", chunk_id),
                )
        conn.commit()


if __name__ == "__main__":
    main()

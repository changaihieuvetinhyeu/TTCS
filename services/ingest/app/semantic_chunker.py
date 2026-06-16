from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.llm_client import LLMJsonClient
from app.semantic_models import (
    LOW_VALUE_SECTION_TYPES,
    DocumentSemanticParse,
    SectionType,
    SemanticChunk,
    SemanticChunkBatch,
    is_low_value_section,
)

SECTION_SPLIT_RE = re.compile(
    r"(?m)^(#{1,6}\s+.+|[A-ZÀ-Ỵ0-9IVX]+\.(?:\d+\.?)*\s+.+|\d+\.\d+(?:\.\d+)*\.?\s+.+|\d+\.\s+.+)$"
)

ADMIN_HEADING_PATTERNS = (
    r"mục lục",
    r"quyết định",
    r"lời giới thiệu",
    r"lời nói đầu",
    r"danh mục từ viết tắt",
    r"viết tắt",
    r"tài liệu tham khảo",
    r"phụ lục",
)


SEMANTIC_CHUNK_SYSTEM_PROMPT = """You are a medical document chunker.
Return JSON only using the provided schema.
Split content into semantically coherent chunks aligned to a single heading and a single section type.
Never mix two different section types in one chunk.
Tag low-value content exactly as administrative, abbreviation, reference, or appendix when appropriate.
medical_topic must be a canonical disease/guideline/procedure topic for the chunk.
keywords must be short, medically meaningful phrases.
"""


@dataclass
class SectionBlock:
    heading: str
    content: str


def _normalize_heading(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).strip("# ").strip()


def _split_sections(markdown: str) -> list[SectionBlock]:
    text = (markdown or "").strip()
    if not text:
        return []

    matches = list(SECTION_SPLIT_RE.finditer(text))
    if not matches:
        return [SectionBlock(heading="General", content=text)]

    sections: list[SectionBlock] = []
    for idx, match in enumerate(matches):
        heading = _normalize_heading(match.group(0))
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        content = text[start:end].strip()
        if content:
            sections.append(SectionBlock(heading=heading, content=content))

    if not sections:
        return [SectionBlock(heading="General", content=text)]
    return sections


def _group_sections(
    sections: list[SectionBlock], target_chars: int = 6000
) -> list[list[SectionBlock]]:
    groups: list[list[SectionBlock]] = []
    current: list[SectionBlock] = []
    current_size = 0
    for section in sections:
        section_size = len(section.heading) + len(section.content)
        if current and current_size + section_size > target_chars:
            groups.append(current)
            current = []
            current_size = 0
        current.append(section)
        current_size += section_size
    if current:
        groups.append(current)
    return groups


def _force_low_value_heading(chunk: SemanticChunk) -> SemanticChunk:
    heading = chunk.heading.lower()
    if any(pattern in heading for pattern in ADMIN_HEADING_PATTERNS):
        if "viết tắt" in heading:
            chunk.section_type = SectionType.abbreviation
        elif "tài liệu tham khảo" in heading:
            chunk.section_type = SectionType.reference
        elif "phụ lục" in heading:
            chunk.section_type = SectionType.appendix
        else:
            chunk.section_type = SectionType.administrative
    return chunk


def _coerce_chunk(chunk: SemanticChunk, document_topic: str) -> SemanticChunk:
    chunk.heading = _normalize_heading(chunk.heading)
    chunk.chunk_text = re.sub(r"\s+", " ", chunk.chunk_text).strip()
    chunk.medical_topic = (
        re.sub(r"\s+", " ", (chunk.medical_topic or document_topic)).strip()
        or document_topic
    )
    chunk = _force_low_value_heading(chunk)
    return chunk


def _infer_section_type_from_heading(heading: str) -> SectionType:
    normalized = heading.lower()
    if any(pattern in normalized for pattern in ADMIN_HEADING_PATTERNS):
        if "viết tắt" in normalized:
            return SectionType.abbreviation
        if "tài liệu tham khảo" in normalized:
            return SectionType.reference
        if "phụ lục" in normalized:
            return SectionType.appendix
        return SectionType.administrative
    if "điều trị" in normalized or "phác đồ" in normalized:
        return SectionType.treatment
    if "liều" in normalized or "dosage" in normalized:
        return SectionType.dosage
    if "chẩn đoán" in normalized:
        return SectionType.diagnosis
    if "triệu chứng" in normalized:
        return SectionType.symptom
    if "biến chứng" in normalized:
        return SectionType.complication
    if "phòng bệnh" in normalized or "dự phòng" in normalized:
        return SectionType.prevention
    return SectionType.introduction


def _salvage_chunk(
    item: dict[str, Any],
    *,
    fallback_heading: str,
    document_topic: str,
) -> SemanticChunk | None:
    chunk_text = re.sub(r"\s+", " ", str(item.get("chunk_text") or "")).strip()
    if not chunk_text:
        return None

    heading = _normalize_heading(
        str(item.get("heading") or fallback_heading or "General")
    )
    medical_topic = (
        re.sub(
            r"\s+", " ", str(item.get("medical_topic") or document_topic or "")
        ).strip()
        or document_topic
    )
    section_type_raw = str(item.get("section_type") or "").strip()
    try:
        section_type = SectionType(section_type_raw)
    except Exception:
        section_type = _infer_section_type_from_heading(heading)

    keywords = item.get("keywords")
    if not isinstance(keywords, list):
        keywords = []

    try:
        return SemanticChunk(
            chunk_text=chunk_text,
            heading=heading,
            section_type=section_type,
            medical_topic=medical_topic,
            keywords=keywords,
            page_start=item.get("page_start"),
            page_end=item.get("page_end"),
        )
    except Exception:
        return None


def _parse_chunk_batch(
    payload: Any,
    *,
    group: list[SectionBlock],
    document_topic: str,
) -> list[SemanticChunk]:
    if isinstance(payload, SemanticChunkBatch):
        return payload.chunks

    try:
        return SemanticChunkBatch.model_validate(payload).chunks
    except ValidationError:
        pass

    raw_chunks = []
    if isinstance(payload, dict):
        raw_chunks = payload.get("chunks") or []
    elif isinstance(payload, list):
        raw_chunks = payload

    if not isinstance(raw_chunks, list):
        return []

    salvaged: list[SemanticChunk] = []
    default_heading = group[0].heading if group else "General"
    for item in raw_chunks:
        if isinstance(item, SemanticChunk):
            salvaged.append(item)
            continue
        if not isinstance(item, dict):
            continue
        chunk = _salvage_chunk(
            item,
            fallback_heading=default_heading,
            document_topic=document_topic,
        )
        if chunk is not None:
            salvaged.append(chunk)
    return salvaged


class SemanticChunker:
    def __init__(
        self, llm_client: LLMJsonClient, max_output_tokens: int = 4000
    ) -> None:
        self.llm_client = llm_client
        self.max_output_tokens = max_output_tokens

    def chunk_document(
        self,
        *,
        markdown: str,
        document_metadata: DocumentSemanticParse,
        file_label: str,
    ) -> list[SemanticChunk]:
        sections = _split_sections(markdown)
        groups = _group_sections(sections)
        all_chunks: list[SemanticChunk] = []

        for idx, group in enumerate(groups, start=1):
            group_prompt = "\n\n".join(
                f"## {section.heading}\n{section.content}" for section in group
            )
            user_prompt = (
                f"Document title: {document_metadata.title}\n"
                f"Primary topic: {document_metadata.title}\n"
                f"Language: {document_metadata.language}\n"
                f"Convert the following medical content into semantic chunks.\n"
                f"Group index: {idx}/{len(groups)}\n\n"
                f"{group_prompt}"
            )
            payload = self.llm_client.generate_structured(
                system_prompt=SEMANTIC_CHUNK_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_schema=SemanticChunkBatch,
                max_tokens=self.max_output_tokens,
                request_label=f"semantic_chunk:{file_label}:{idx}",
            )
            if payload is None:
                continue

            parsed_chunks = _parse_chunk_batch(
                payload,
                group=group,
                document_topic=document_metadata.title,
            )
            for chunk in parsed_chunks:
                coerced = _coerce_chunk(chunk, document_metadata.title)
                if not coerced.chunk_text:
                    continue
                all_chunks.append(coerced)

        if all_chunks:
            return all_chunks

        fallback_heading = sections[0].heading if sections else "General"
        fallback_type = (
            SectionType.administrative
            if any(
                pattern in fallback_heading.lower()
                for pattern in ADMIN_HEADING_PATTERNS
            )
            else SectionType.introduction
        )
        return [
            SemanticChunk(
                chunk_text=markdown,
                heading=fallback_heading,
                section_type=fallback_type,
                medical_topic=document_metadata.title,
                keywords=[],
            )
        ]


def build_chunk_metadata(
    doc_key: str, title: str, language: str, status: str, chunk: SemanticChunk
) -> dict:
    return {
        "doc_key": doc_key,
        "title": title,
        "medical_topic": chunk.medical_topic,
        "section_type": chunk.section_type.value,
        "heading": chunk.heading,
        "is_low_value": is_low_value_section(chunk.section_type),
        "language": language,
        "status": status,
    }

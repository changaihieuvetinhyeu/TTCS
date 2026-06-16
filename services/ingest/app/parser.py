from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import frontmatter
import yaml
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from pypdf import PdfReader

from app.chunker import normalize_text
from app.llm_client import LLMJsonClient
from app.prompt_loader import load_prompt

ALLOWED_STATUSES = {"approved", "draft", "review", "deprecated"}
TEXT_EXTENSIONS = {".md", ".markdown", ".txt"}
RICH_EXTENSIONS = {".html", ".htm", ".pdf", ".docx"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | RICH_EXTENSIONS
DEFAULT_SOURCE = "auto_ingest"
DEFAULT_LANGUAGE = "vi"
DEFAULT_OWNER = "kb-review-queue"
FILE_TYPE_CATEGORY_MAP = {
    "pdf": "document",
    "docx": "document",
    "html": "web_content",
    "htm": "web_content",
    "md": "knowledge_base",
    "markdown": "knowledge_base",
    "txt": "document",
}
CATEGORY_HINTS = {
    "laboratory": ("xét nghiệm", "máu", "siêu âm", "kết quả"),
    "admin": ("đặt lịch", "bảo hiểm", "cccd", "giấy tờ", "lễ tân", "thanh toán"),
    "clinical_guidance": ("triệu chứng", "bác sĩ", "khám", "theo dõi"),
}
OWNER_HINTS = {
    "laboratory": "lab-review-queue",
    "admin": "frontdesk-review-queue",
    "clinical_guidance": "clinical-review-queue",
}
GEMINI_FIRST_EXTENSIONS = {".pdf", ".docx", ".html", ".htm", ".txt"}
BAD_TITLE_PATTERNS = (
    r"^bộ y tế$",
    r"^quyết định:?$",
    r"^mở đầu$",
    r"^lời giới thiệu$",
    r"^nội dung$",
    r"^phụ lục$",
    r"^general$",
    r"^www\..*",
    r"^syt_.*",
)
DEFAULT_DOCUMENT_PARSE_SYSTEM_PROMPT = (
    "Return exactly one valid JSON object only with keys: "
    "title, source, category, owner, language, status, review_notes, clean_markdown. "
    "Do not add markdown fences or explanations."
)


@dataclass
class ParsedDocument:
    path: Path
    doc_key: str
    title: str
    source: str | None
    category: str | None
    owner: str | None
    language: str
    status: str
    approved_by: str | None
    effective_date: str | None
    expires_at: str | None
    raw_metadata: dict
    content: str
    auto_generated_metadata: bool = False
    metadata_path: Path | None = None
    extraction_mode: str = "local"


def _to_iso_date(value: object) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value.isoformat()
    value_str = str(value).strip()
    return value_str or None


def _json_safe(value: Any):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, tuple):
        return [_json_safe(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _slugify(value: str) -> str:
    slug = value.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    return slug.strip("-")


def _looks_like_generic_title(value: str | None) -> bool:
    cleaned = re.sub(r"\s+", " ", (value or "")).strip()
    normalized = cleaned.lower()
    if not cleaned:
        return True
    if len(cleaned) < 6:
        return True
    if any(re.search(pattern, normalized) for pattern in BAD_TITLE_PATTERNS):
        return True
    if not re.search(r"[A-Za-zÀ-ỹ]", cleaned):
        return True
    return False


def _guess_title_from_content(path: Path, content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if len(stripped) >= 6 and not _looks_like_generic_title(stripped):
            return stripped[:160]
    fallback = path.stem.replace("_", " ").replace("-", " ").strip()
    return fallback[:160]


def _sanitize_title(path: Path, title: str | None, content: str) -> str:
    candidate = re.sub(r"\s+", " ", (title or "")).strip()
    if candidate and not _looks_like_generic_title(candidate):
        return candidate[:160]
    return _guess_title_from_content(path, content)


def _guess_category(path: Path, content: str) -> str:
    haystack = f"{path.name.lower()} {content.lower()[:2000]}"
    for category, hints in CATEGORY_HINTS.items():
        if any(hint in haystack for hint in hints):
            return category
    return FILE_TYPE_CATEGORY_MAP.get(path.suffix.lower().lstrip("."), "document")


def _guess_source(path: Path) -> str:
    parent = path.parent.name.lower()
    if parent in {"website", "web", "site"}:
        return "website"
    if parent in {"policy", "policies"}:
        return "policy"
    return DEFAULT_SOURCE


def _guess_owner(category: str) -> str:
    return OWNER_HINTS.get(category, DEFAULT_OWNER)


def _sidecar_candidates(path: Path) -> list[Path]:
    return [
        path.with_suffix(path.suffix + ".meta.yaml"),
        path.with_suffix(path.suffix + ".meta.yml"),
        path.with_suffix(path.suffix + ".meta.json"),
        path.with_suffix(".meta.yaml"),
        path.with_suffix(".meta.yml"),
        path.with_suffix(".meta.json"),
        path.with_suffix(path.suffix + ".meta.auto.yaml"),
        path.with_suffix(".meta.auto.yaml"),
    ]


def find_metadata_path(path: Path) -> Path | None:
    for candidate in _sidecar_candidates(path):
        if candidate.exists():
            return candidate
    return None


def _load_markdown_document(path: Path) -> tuple[dict[str, Any], str]:
    post = frontmatter.load(path)
    metadata = dict(post.metadata or {})
    content = normalize_text(post.content or "")
    return metadata, content


def _load_sidecar_metadata(path: Path) -> tuple[dict[str, Any], Path | None]:
    for candidate in _sidecar_candidates(path):
        if not candidate.exists():
            continue
        raw = candidate.read_text(encoding="utf-8")
        if candidate.suffix == ".json":
            data = json.loads(raw)
        else:
            data = yaml.safe_load(raw) or {}
        if not isinstance(data, dict):
            raise ValueError(f"{candidate.name}: metadata sidecar must be an object")
        return data, candidate
    return {}, None


def _load_html_text(path: Path) -> str:
    html = path.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return normalize_text(soup.get_text("\n"))


def _load_pdf_text(path: Path) -> str:
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return normalize_text("\n\n".join(pages))


def _load_docx_text(path: Path) -> str:
    document = DocxDocument(str(path))
    paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
    return normalize_text("\n\n".join(paragraphs))


def _parse_document_with_gemini(
    path: Path,
    llm_client: LLMJsonClient,
    metadata_max_output_tokens: int = 600,
    text_max_output_tokens: int = 16000,
) -> tuple[dict[str, Any], str, Path | None] | None:
    metadata_system_prompt = load_prompt(
        "document_metadata_system_prompt.txt",
        DEFAULT_DOCUMENT_PARSE_SYSTEM_PROMPT,
    )
    metadata_payload = llm_client.complete_json(
        system_prompt=metadata_system_prompt,
        user_prompt=(
            "Infer draft metadata for this document.\n" f"File name: {path.name}\n"
        ),
        max_tokens=metadata_max_output_tokens,
        file_path=path,
        request_label=f"document_metadata:{path.name}",
    )
    if not isinstance(metadata_payload, dict):
        return None

    markdown_system_prompt = load_prompt(
        "document_markdown_system_prompt.txt",
        "Extract the document into clean markdown only.",
    )
    clean_markdown = llm_client.complete_text(
        system_prompt=markdown_system_prompt,
        user_prompt=(
            "Convert this document into clean markdown for chunking and retrieval.\n"
            f"File name: {path.name}\n"
        ),
        max_tokens=text_max_output_tokens,
        file_path=path,
        request_label=f"document_markdown:{path.name}",
    )
    if not isinstance(clean_markdown, str) or not clean_markdown.strip():
        return None

    metadata = {
        "title": metadata_payload.get("title"),
        "source": metadata_payload.get("source"),
        "category": metadata_payload.get("category"),
        "owner": metadata_payload.get("owner"),
        "language": metadata_payload.get("language"),
        "status": metadata_payload.get("status"),
        "review_notes": metadata_payload.get("review_notes"),
        "metadata_mode": "auto_generated",
        "document_llm_parsed": True,
        "extraction_mode": "gemini_document_first",
    }
    return metadata, normalize_text(clean_markdown), _load_sidecar_metadata(path)[1]


def _load_rich_document(path: Path) -> tuple[dict[str, Any], str, Path | None]:
    metadata, metadata_path = _load_sidecar_metadata(path)

    if path.suffix.lower() in {".html", ".htm"}:
        content = _load_html_text(path)
    elif path.suffix.lower() == ".pdf":
        content = _load_pdf_text(path)
    elif path.suffix.lower() == ".docx":
        content = _load_docx_text(path)
    else:
        content = normalize_text(path.read_text(encoding="utf-8"))

    return metadata, content, metadata_path


def _load_rich_document_with_fallback(
    path: Path,
    llm_client: LLMJsonClient | None = None,
    pdf_min_text_chars: int = 200,
    pdf_extract_max_tokens: int = 12000,
    enable_pdf_fallback: bool = True,
) -> tuple[dict[str, Any], str, Path | None]:
    metadata, content, metadata_path = _load_rich_document(path)
    extraction_mode = "local"

    if (
        enable_pdf_fallback
        and path.suffix.lower() == ".pdf"
        and len((content or "").strip()) < pdf_min_text_chars
        and llm_client is not None
        and llm_client.enabled
        and llm_client.provider == "gemini"
    ):
        fallback_content = llm_client.extract_document_text(
            file_path=path,
            max_tokens=pdf_extract_max_tokens,
        )
        if isinstance(fallback_content, str) and fallback_content.strip():
            content = normalize_text(fallback_content)
            extraction_mode = "gemini_pdf_fallback"

    metadata = dict(metadata)
    metadata["extraction_mode"] = extraction_mode
    return metadata, content, metadata_path


def _load_document_payload(
    path: Path,
    llm_client: LLMJsonClient | None = None,
    gemini_document_first: bool = False,
    gemini_document_parse_max_output_tokens: int = 16000,
    gemini_document_metadata_max_output_tokens: int = 600,
    gemini_document_text_max_output_tokens: int = 16000,
    pdf_min_text_chars: int = 200,
    pdf_extract_max_tokens: int = 12000,
    enable_pdf_fallback: bool = True,
) -> tuple[dict[str, Any], str, Path | None]:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"{path.name}: unsupported file type {suffix}")

    if suffix in TEXT_EXTENSIONS:
        metadata, content = _load_markdown_document(path)
        if metadata:
            return metadata, content, path
        sidecar_metadata, sidecar_path = _load_sidecar_metadata(path)
        return sidecar_metadata, content, sidecar_path

    if (
        gemini_document_first
        and llm_client is not None
        and llm_client.enabled
        and llm_client.provider == "gemini"
        and suffix in GEMINI_FIRST_EXTENSIONS
    ):
        gemini_payload = _parse_document_with_gemini(
            path,
            llm_client=llm_client,
            metadata_max_output_tokens=gemini_document_metadata_max_output_tokens,
            text_max_output_tokens=gemini_document_text_max_output_tokens
            or gemini_document_parse_max_output_tokens,
        )
        if gemini_payload is not None:
            return gemini_payload

    return _load_rich_document_with_fallback(
        path,
        llm_client=llm_client,
        pdf_min_text_chars=pdf_min_text_chars,
        pdf_extract_max_tokens=pdf_extract_max_tokens,
        enable_pdf_fallback=enable_pdf_fallback,
    )


def _infer_missing_metadata(
    path: Path,
    metadata: dict[str, Any],
    content: str,
    auto_metadata_mode: str = "draft",
) -> tuple[dict[str, Any], bool]:
    normalized = dict(metadata)
    auto_generated = False
    review_required_fields: list[str] = []
    category = normalized.get("category") or _guess_category(path, content)
    title = _sanitize_title(path, normalized.get("title"), content)

    inferred_values = {
        "doc_key": normalized.get("doc_key") or _slugify(path.stem),
        "title": title,
        "source": normalized.get("source") or _guess_source(path),
        "category": category,
        "owner": normalized.get("owner") or _guess_owner(category),
        "language": normalized.get("language") or DEFAULT_LANGUAGE,
    }

    for key, value in inferred_values.items():
        if not normalized.get(key) and value:
            normalized[key] = value
            auto_generated = True
            review_required_fields.append(key)

    if not normalized.get("status"):
        normalized["status"] = "review" if auto_metadata_mode == "draft" else "draft"
        auto_generated = True
        review_required_fields.append("status")

    if normalized.get("status") != "approved":
        normalized["approved_by"] = normalized.get("approved_by")
        normalized["effective_date"] = _to_iso_date(normalized.get("effective_date"))

    if auto_generated:
        normalized["metadata_mode"] = "auto_generated"
        normalized["review_required_fields"] = sorted(set(review_required_fields))
        normalized["review_notes"] = (
            "Auto-generated metadata draft. Review title/category/source/owner/status before approving."
        )

    return normalized, auto_generated


def _normalize_metadata(
    path: Path,
    metadata: dict[str, Any],
    content: str,
    auto_metadata_mode: str = "draft",
) -> tuple[dict[str, Any], bool]:
    normalized, auto_generated = _infer_missing_metadata(
        path, metadata, content, auto_metadata_mode
    )

    normalized["doc_key"] = str(
        normalized.get("doc_key") or _slugify(path.stem)
    ).strip()
    normalized["title"] = _sanitize_title(path, normalized.get("title"), content)
    normalized["source"] = normalized.get("source")
    normalized["category"] = normalized.get("category")
    normalized["owner"] = normalized.get("owner")
    normalized["language"] = str(normalized.get("language", DEFAULT_LANGUAGE)).strip()
    normalized["status"] = str(normalized.get("status", "review")).strip().lower()
    normalized["approved_by"] = normalized.get("approved_by")
    normalized["effective_date"] = _to_iso_date(normalized.get("effective_date"))
    normalized["expires_at"] = _to_iso_date(normalized.get("expires_at"))
    normalized["file_type"] = path.suffix.lower().lstrip(".")
    normalized["ingest_source_path"] = str(path)
    normalized["extraction_mode"] = normalized.get("extraction_mode", "local")
    normalized["auto_generated_metadata"] = auto_generated
    return normalized, auto_generated


def _validate_metadata(path: Path, metadata: dict[str, Any]) -> None:
    missing = [
        field
        for field in ("doc_key", "title", "source", "category", "owner")
        if not metadata.get(field)
    ]
    if missing:
        raise ValueError(
            f"{path.name}: missing required metadata fields {', '.join(missing)}"
        )

    status = metadata["status"]
    if status not in ALLOWED_STATUSES:
        raise ValueError(
            f"{path.name}: invalid status '{status}', expected one of {sorted(ALLOWED_STATUSES)}"
        )

    if status == "approved":
        approved_missing = [
            field
            for field in ("approved_by", "effective_date")
            if not metadata.get(field)
        ]
        if approved_missing:
            raise ValueError(
                f"{path.name}: approved documents require {', '.join(approved_missing)}"
            )


def write_generated_metadata(path: Path, metadata: dict[str, Any]) -> Path:
    output_path = path.with_suffix(path.suffix + ".meta.auto.yaml")
    serializable = {
        key: value
        for key, value in metadata.items()
        if key not in {"ingest_source_path", "file_type", "auto_generated_metadata"}
    }
    output_path.write_text(
        yaml.safe_dump(serializable, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return output_path


def parse_document(
    path: Path,
    only_approved: bool = True,
    auto_metadata_mode: str = "draft",
    llm_client: LLMJsonClient | None = None,
    gemini_document_first: bool = False,
    gemini_document_parse_max_output_tokens: int = 16000,
    gemini_document_metadata_max_output_tokens: int = 600,
    gemini_document_text_max_output_tokens: int = 16000,
    pdf_min_text_chars: int = 200,
    pdf_extract_max_tokens: int = 12000,
    enable_pdf_fallback: bool = True,
) -> ParsedDocument | None:
    metadata, content, metadata_path = _load_document_payload(
        path,
        llm_client=llm_client,
        gemini_document_first=gemini_document_first,
        gemini_document_parse_max_output_tokens=gemini_document_parse_max_output_tokens,
        gemini_document_metadata_max_output_tokens=gemini_document_metadata_max_output_tokens,
        gemini_document_text_max_output_tokens=gemini_document_text_max_output_tokens,
        pdf_min_text_chars=pdf_min_text_chars,
        pdf_extract_max_tokens=pdf_extract_max_tokens,
        enable_pdf_fallback=enable_pdf_fallback,
    )
    normalized_metadata, auto_generated = _normalize_metadata(
        path, metadata, content, auto_metadata_mode
    )
    _validate_metadata(path, normalized_metadata)

    status = normalized_metadata["status"]
    if only_approved and status != "approved":
        return None

    expires_at = normalized_metadata["expires_at"]
    if expires_at and expires_at < date.today().isoformat():
        return None

    if not content:
        return None

    safe_metadata = _json_safe(normalized_metadata)

    return ParsedDocument(
        path=path,
        doc_key=normalized_metadata["doc_key"],
        title=normalized_metadata["title"],
        source=normalized_metadata["source"],
        category=normalized_metadata["category"],
        owner=normalized_metadata["owner"],
        language=normalized_metadata["language"],
        status=status,
        approved_by=normalized_metadata["approved_by"],
        effective_date=normalized_metadata["effective_date"],
        expires_at=expires_at,
        raw_metadata=safe_metadata,
        content=content,
        auto_generated_metadata=auto_generated,
        metadata_path=metadata_path,
        extraction_mode=normalized_metadata.get("extraction_mode", "local"),
    )

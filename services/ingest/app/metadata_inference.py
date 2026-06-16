from __future__ import annotations

from app.llm_client import LLMJsonClient
from app.parser import ParsedDocument
from app.prompt_loader import load_prompt

DEFAULT_METADATA_SYSTEM_PROMPT = (
    "Return exactly one valid JSON object only. "
    "Infer draft metadata for a clinic knowledge document. "
    "Do not add markdown, code fences, or explanations. "
    "Use only keys: title, source, category, owner, language, status, review_notes. "
    "Status must be review or draft."
)


class MetadataInferencer:
    def __init__(self, llm_client: LLMJsonClient) -> None:
        self.llm_client = llm_client
        self.system_prompt = self._load_system_prompt()

    def _load_system_prompt(self) -> str:
        return load_prompt("metadata_system_prompt.txt", DEFAULT_METADATA_SYSTEM_PROMPT)

    def enrich(self, doc: ParsedDocument) -> ParsedDocument:
        if not self.llm_client.enabled or not doc.auto_generated_metadata:
            return doc
        if doc.raw_metadata.get("document_llm_parsed"):
            return doc

        payload = self.llm_client.complete_json(
            system_prompt=self.system_prompt,
            user_prompt=(
                "Infer the best draft metadata for this document.\n"
                "Allowed categories: clinical_guidance, drug_information, procedure, laboratory, administrative, public_health.\n"
                "Allowed owners: lab-review-queue, frontdesk-review-queue, clinical-review-queue, kb-review-queue.\n"
                "Return JSON object with keys: title, source, category, owner, language, status, review_notes.\n\n"
                f"Path: {doc.path.name}\n"
                f"Current title: {doc.title}\n"
                f"Current category: {doc.category}\n"
                f"Current owner: {doc.owner}\n"
                f"Content preview:\n{doc.content[:2500]}"
            ),
            max_tokens=250,
            file_path=doc.path if doc.path.suffix.lower() == ".pdf" else None,
            request_label=f"metadata:{doc.path.name}",
        )

        if not isinstance(payload, dict):
            return doc

        raw = dict(doc.raw_metadata)
        for key in ("title", "source", "category", "owner", "language", "review_notes"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                raw[key] = value.strip()

        status = payload.get("status")
        if isinstance(status, str) and status.strip().lower() in {"review", "draft"}:
            raw["status"] = status.strip().lower()

        doc.title = raw.get("title", doc.title)
        doc.source = raw.get("source", doc.source)
        doc.category = raw.get("category", doc.category)
        doc.owner = raw.get("owner", doc.owner)
        doc.language = raw.get("language", doc.language)
        doc.status = raw.get("status", doc.status)
        doc.raw_metadata = raw
        return doc

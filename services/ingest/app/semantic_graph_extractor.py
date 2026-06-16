from __future__ import annotations

from app.llm_client import LLMJsonClient
from app.semantic_models import (
    LOW_VALUE_SECTION_TYPES,
    SemanticChunk,
    SemanticTripletBatch,
)

TRIPLET_SYSTEM_PROMPT = """You are a medical knowledge graph extractor.
Return JSON only using the provided schema.
Extract only high-confidence semantic medical triplets.
Do not create structural document relations.
Do not infer facts that are absent from the chunk.
Skip administrative, abbreviation, appendix, and reference content.
"""


class SemanticGraphExtractor:
    def __init__(
        self, llm_client: LLMJsonClient, max_output_tokens: int = 1200
    ) -> None:
        self.llm_client = llm_client
        self.max_output_tokens = max_output_tokens

    def extract_triplets(
        self, *, chunk: SemanticChunk, file_label: str
    ) -> SemanticTripletBatch:
        if chunk.section_type in LOW_VALUE_SECTION_TYPES:
            return SemanticTripletBatch()

        payload = self.llm_client.generate_structured(
            system_prompt=TRIPLET_SYSTEM_PROMPT,
            user_prompt=(
                f"Medical topic: {chunk.medical_topic}\n"
                f"Heading: {chunk.heading}\n"
                f"Section type: {chunk.section_type.value}\n"
                "Extract only semantic medical triplets from this chunk.\n\n"
                f"{chunk.chunk_text}"
            ),
            response_schema=SemanticTripletBatch,
            max_tokens=self.max_output_tokens,
            request_label=f"semantic_triplets:{file_label}:{chunk.heading[:40]}",
        )
        if payload is None:
            return SemanticTripletBatch()
        return (
            payload
            if isinstance(payload, SemanticTripletBatch)
            else SemanticTripletBatch.model_validate(payload)
        )

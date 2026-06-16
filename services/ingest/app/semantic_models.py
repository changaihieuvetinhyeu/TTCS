from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class IntentType(str, Enum):
    general = "general"
    definition = "definition"
    diagnosis = "diagnosis"
    treatment = "treatment"
    dosage = "dosage"
    emergency = "emergency"
    prevention = "prevention"
    follow_up = "follow_up"
    procedure = "procedure"
    prognosis = "prognosis"


class SectionType(str, Enum):
    administrative = "administrative"
    introduction = "introduction"
    definition = "definition"
    epidemiology = "epidemiology"
    etiology = "etiology"
    risk_factor = "risk_factor"
    symptom = "symptom"
    diagnosis = "diagnosis"
    diagnostic_criteria = "diagnostic_criteria"
    differential_diagnosis = "differential_diagnosis"
    treatment = "treatment"
    dosage = "dosage"
    emergency = "emergency"
    procedure = "procedure"
    prevention = "prevention"
    follow_up = "follow_up"
    complication = "complication"
    contraindication = "contraindication"
    warning = "warning"
    appendix = "appendix"
    reference = "reference"
    abbreviation = "abbreviation"


class RelationType(str, Enum):
    HAS_SYMPTOM = "HAS_SYMPTOM"
    HAS_RISK_FACTOR = "HAS_RISK_FACTOR"
    HAS_DIAGNOSTIC_TEST = "HAS_DIAGNOSTIC_TEST"
    HAS_DIAGNOSTIC_CRITERIA = "HAS_DIAGNOSTIC_CRITERIA"
    HAS_TREATMENT = "HAS_TREATMENT"
    HAS_DRUG = "HAS_DRUG"
    HAS_DOSAGE = "HAS_DOSAGE"
    HAS_PROCEDURE = "HAS_PROCEDURE"
    HAS_COMPLICATION = "HAS_COMPLICATION"
    HAS_CONTRAINDICATION = "HAS_CONTRAINDICATION"
    HAS_PREVENTION = "HAS_PREVENTION"
    REQUIRES_FOLLOW_UP = "REQUIRES_FOLLOW_UP"


class EntityType(str, Enum):
    disease = "disease"
    symptom = "symptom"
    drug = "drug"
    active_ingredient = "active_ingredient"
    procedure = "procedure"
    test = "test"
    anatomy = "anatomy"
    guideline = "guideline"
    treatment = "treatment"


LOW_VALUE_SECTION_TYPES = {
    SectionType.administrative,
    SectionType.abbreviation,
    SectionType.reference,
    SectionType.appendix,
}


class IntentRouterResult(BaseModel):
    entities: list[str] = Field(default_factory=list)
    canonical_entities: list[str] = Field(default_factory=list)
    intent: IntentType
    target_section_types: list[SectionType]
    confidence: float = Field(ge=0.0, le=1.0)


class SemanticChunk(BaseModel):
    chunk_text: str = Field(min_length=1)
    heading: str = Field(min_length=1)
    section_type: SectionType
    medical_topic: str = Field(min_length=1)
    keywords: list[str] = Field(default_factory=list)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)

    @field_validator("chunk_text", "heading", "medical_topic")
    @classmethod
    def normalize_whitespace(cls, value: str) -> str:
        return " ".join(value.split()).strip()

    @field_validator("keywords")
    @classmethod
    def normalize_keywords(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            clean = " ".join((item or "").split()).strip()
            if not clean:
                continue
            lowered = clean.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            normalized.append(clean)
        return normalized


class SemanticChunkBatch(BaseModel):
    chunks: list[SemanticChunk] = Field(default_factory=list)


class SemanticTriplet(BaseModel):
    source: str = Field(min_length=1)
    source_type: EntityType
    relation: RelationType
    target: str = Field(min_length=1)
    target_type: EntityType
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("source", "target")
    @classmethod
    def normalize_term(cls, value: str) -> str:
        return " ".join(value.split()).strip()


class SemanticTripletBatch(BaseModel):
    triplets: list[SemanticTriplet] = Field(default_factory=list)


class ChunkMetadataRecord(BaseModel):
    doc_key: str
    title: str
    medical_topic: str
    section_type: SectionType
    heading: str
    is_low_value: bool
    language: str = "vi"
    status: str = "approved"


class DocumentSemanticParse(BaseModel):
    title: str = Field(min_length=1)
    source: str | None = None
    category: str | None = None
    owner: str | None = None
    language: str = "vi"
    status: str = "review"
    review_notes: str | None = None


def is_low_value_section(section_type: SectionType) -> bool:
    return section_type in LOW_VALUE_SECTION_TYPES

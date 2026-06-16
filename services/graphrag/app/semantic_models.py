from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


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


class IntentRouterResult(BaseModel):
    entities: list[str] = Field(default_factory=list)
    canonical_entities: list[str] = Field(default_factory=list)
    intent: IntentType
    target_section_types: list[SectionType]
    confidence: float = Field(ge=0.0, le=1.0)

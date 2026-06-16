from __future__ import annotations

import re
from typing import Iterable

from app.semantic_models import IntentRouterResult, IntentType, SectionType

CANONICAL_ENTITY_ALIASES: dict[str, tuple[str, ...]] = {
    "hệ thống a-care": (
        "a-care",
        "acare",
        "a care",
        "hệ thống a-care",
        "hệ thống acare",
    ),
    "bệnh nhân": ("bệnh nhân", "patient", "người bệnh"),
    "bác sĩ": ("bác sĩ", "doctor"),
    "quản trị viên": ("quản trị viên", "admin", "administrator"),
    "khách chưa đăng nhập": ("khách", "guest", "chưa đăng nhập"),
    "chronic obstructive pulmonary disease": (
        "copd",
        "bptnmt",
        "bệnh phổi tắc nghẽn mạn tính",
        "chronic obstructive pulmonary disease",
    ),
    "asthma": ("hen", "hen phế quản", "asthma"),
    "type 2 diabetes mellitus": (
        "đái tháo đường típ 2",
        "đái tháo đường type 2",
        "đái tháo đường tuýp 2",
        "type 2 diabetes",
        "type 2 diabetes mellitus",
        "tiểu đường típ 2",
    ),
    "hypertension": ("tăng huyết áp", "hypertension"),
    "heart failure": (
        "suy tim",
        "suy tim mạn",
        "suy tim mạn tính",
        "heart failure",
        "congestive heart failure",
    ),
    "chronic kidney disease": (
        "bệnh thận mạn",
        "bệnh thận mạn tính",
        "suy thận mạn",
        "chronic kidney disease",
        "ckd",
    ),
    "breast cancer": ("ung thư vú", "breast cancer"),
    "liver cancer": ("ung thư gan", "ung thư biểu mô tế bào gan", "liver cancer"),
}

INTENT_KEYWORDS: dict[IntentType, tuple[str, ...]] = {
    IntentType.treatment: (
        "điều trị",
        "phác đồ",
        "thuốc",
        "treatment",
        "therapy",
        "treat",
        "drug",
        "drugs",
        "medication",
        "medications",
        "management",
        "manage",
    ),
    IntentType.dosage: ("liều", "liều dùng", "dosage", "dose", "dosing"),
    IntentType.diagnosis: (
        "chẩn đoán",
        "xét nghiệm",
        "chuẩn đoán",
        "diagnosis",
        "diagnostic",
        "test",
        "diagnose",
    ),
    IntentType.definition: ("là gì", "định nghĩa", "what is", "definition", "overview"),
    IntentType.procedure: ("thủ thuật", "phẫu thuật", "procedure", "surgery"),
    IntentType.prevention: ("phòng ngừa", "dự phòng", "prevention", "prevent"),
    IntentType.follow_up: ("theo dõi", "tái khám", "follow up", "follow-up"),
    IntentType.prognosis: ("tiên lượng", "prognosis"),
    IntentType.emergency: ("cấp cứu", "khẩn cấp", "emergency"),
}

INTENT_TO_SECTION_TYPES: dict[IntentType, list[SectionType]] = {
    IntentType.general: [
        SectionType.definition,
        SectionType.diagnosis,
        SectionType.treatment,
    ],
    IntentType.definition: [SectionType.definition, SectionType.introduction],
    IntentType.diagnosis: [SectionType.diagnosis, SectionType.diagnostic_criteria],
    IntentType.treatment: [SectionType.treatment, SectionType.dosage],
    IntentType.dosage: [SectionType.dosage, SectionType.treatment],
    IntentType.emergency: [SectionType.emergency, SectionType.treatment],
    IntentType.prevention: [SectionType.prevention, SectionType.warning],
    IntentType.follow_up: [SectionType.follow_up, SectionType.treatment],
    IntentType.procedure: [SectionType.procedure, SectionType.treatment],
    IntentType.prognosis: [SectionType.complication, SectionType.follow_up],
}


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _extract_entities_from_query(query: str) -> list[str]:
    return [part for part in re.split(r"\W+", query) if len(part) >= 3][:6]


def _detect_canonical_entities(query: str) -> list[str]:
    normalized = _normalize_text(query)
    detected: list[str] = []
    for canonical, aliases in CANONICAL_ENTITY_ALIASES.items():
        if any(_alias_matches(normalized, alias) for alias in aliases):
            detected.append(canonical)
    return detected


def _alias_matches(normalized: str, alias: str) -> bool:
    normalized_alias = _normalize_text(alias)
    if not normalized_alias:
        return False
    return (
        re.search(rf"(?<!\w){re.escape(normalized_alias)}(?!\w)", normalized)
        is not None
    )


def _detect_intent(query: str) -> IntentType:
    normalized = _normalize_text(query)
    for intent, keywords in INTENT_KEYWORDS.items():
        if any(keyword in normalized for keyword in keywords):
            return intent
    return IntentType.general


class IntentRouter:
    def __init__(self, *_args, **_kwargs) -> None:
        self.enabled = True

    def route(self, query: str) -> IntentRouterResult:
        canonical_entities = _detect_canonical_entities(query)
        intent = _detect_intent(query)
        target_section_types = INTENT_TO_SECTION_TYPES.get(
            intent, INTENT_TO_SECTION_TYPES[IntentType.general]
        )
        confidence = 0.35
        if canonical_entities:
            confidence += 0.4
        if intent != IntentType.general:
            confidence += 0.25

        return IntentRouterResult(
            entities=_extract_entities_from_query(query),
            canonical_entities=list(dict.fromkeys(canonical_entities)),
            intent=intent,
            target_section_types=target_section_types,
            confidence=min(confidence, 1.0),
        )

    def _fallback(
        self, query: str, canonical_entities: Iterable[str]
    ) -> IntentRouterResult:
        return IntentRouterResult(
            entities=_extract_entities_from_query(query),
            canonical_entities=list(dict.fromkeys(canonical_entities)),
            intent=IntentType.general,
            target_section_types=INTENT_TO_SECTION_TYPES[IntentType.general],
            confidence=0.0,
        )

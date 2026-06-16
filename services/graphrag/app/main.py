from __future__ import annotations

import base64
import logging
import re
import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware

from app.asr_service import fetch_asr_remote_config, transcribe_asr
from app.chat_archive import ChatArchiveStore
from app.chat_history import ChatHistoryStore, TokenCounter
from app.chat_policy import (
    build_high_risk_response,
    build_red_flag_response,
    detect_high_risk_request,
    detect_red_flags,
)
from app.config import settings
from app.context_budgeting import build_budgeted_context
from app.intent_router import IntentRouter
from app.llm_client import LLMClient
from app.neo4j_store import Neo4jGraphStore
from app.reranker import Reranker
from app.schemas import (
    ASRConfigResponse,
    ASRTranscribeResponse,
    ChatAuditListResponse,
    ChatAuditScoreRequest,
    ChatAuditScoreResponse,
    ChatCitation,
    ChatHistoryClearResponse,
    ChatHistoryItem,
    ChatHistoryResponse,
    ChatRequest,
    ChatResponse,
    RetrieveHit,
    RetrieveRequest,
    RetrieveResponse,
    TTSConfigResponse,
    TTSSynthesizeRequest,
    TTSTestResponse,
    VisionTestRequest,
    VisionTestResponse,
)
from app.security import ApiSecurityMiddleware
from app.tts_service import clean_tts_text, get_tts_config, synthesize_tts
from app.vision_service import answer_vision

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger(__name__)

app = FastAPI(title="Clinic GraphRAG API", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(ApiSecurityMiddleware)
reranker = Reranker(settings.RERANK_MODEL)
llm_client = LLMClient(settings.LLM_BASE_URL, settings.LLM_API_KEY, settings.LLM_MODEL)
router = IntentRouter()
history_store = (
    ChatHistoryStore(
        settings.REDIS_URL,
        encoding_name=settings.CHAT_HISTORY_TOKEN_ENCODING,
        soft_limit_tokens=settings.CHAT_HISTORY_TOKEN_SOFT_LIMIT,
        max_message_tokens=settings.CHAT_HISTORY_MAX_MESSAGE_TOKENS,
        max_turns=settings.CHAT_HISTORY_MAX_TURNS,
        ttl_sec=settings.CHAT_HISTORY_SESSION_TTL_SEC,
    )
    if settings.CHAT_HISTORY_ENABLED and settings.REDIS_URL
    else None
)
fallback_token_counter = TokenCounter(settings.CHAT_HISTORY_TOKEN_ENCODING)
archive_store = (
    ChatArchiveStore(
        settings.DATABASE_URL,
        encoding_name=settings.CHAT_HISTORY_TOKEN_ENCODING,
    )
    if settings.DATABASE_URL
    else None
)
graph_store = Neo4jGraphStore(
    uri=settings.NEO4J_URI,
    username=settings.NEO4J_USERNAME,
    password=settings.NEO4J_PASSWORD,
    database=settings.NEO4J_DATABASE,
)
umls_graph_store = Neo4jGraphStore(
    uri=settings.UMLS_NEO4J_URI or settings.NEO4J_URI,
    username=settings.UMLS_NEO4J_USERNAME or settings.NEO4J_USERNAME,
    password=settings.UMLS_NEO4J_PASSWORD or settings.NEO4J_PASSWORD,
    database=settings.UMLS_NEO4J_DATABASE or settings.NEO4J_DATABASE,
)

GENERAL_CLINIC_RELATION_HINTS = [
    "has_role",
    "describes",
    "has_section",
    "has_block",
    "has_step",
    "mentions",
    "contains_table",
    "contains_image",
    "default_route",
    "can_access",
    "can_manage",
    "has_capability",
    "supports_guest_access",
    "cannot_access",
]
CLINIC_CANONICAL_ENTITIES = {
    "hệ thống a-care",
    "bệnh nhân",
    "bác sĩ",
    "quản trị viên",
    "khách chưa đăng nhập",
}

CLINIC_QUERY_HINTS = (
    "phòng khám",
    "hệ thống",
    "dịch vụ",
    "chuyên khoa",
    "đặt lịch",
    "lịch hẹn",
    "tái khám",
    "thanh toán",
    "đăng nhập",
    "đăng ký",
    "vai trò",
    "quyền",
    "admin",
    "dashboard",
    "doctor",
    "patient",
    "guest",
    "route",
    "profile",
    "a-care",
    "a* care",
    "acare",
)
MEDICAL_QUERY_HINTS = (
    "triệu chứng",
    "bệnh",
    "thuốc",
    "liều",
    "chẩn đoán",
    "xét nghiệm",
    "điều trị",
    "phác đồ",
    "contraindication",
    "indication",
    "disease",
    "symptom",
    "drug",
    "drugs",
    "dose",
    "dosage",
    "diagnosis",
    "diagnostic",
    "treat",
    "treatment",
    "therapy",
    "procedure",
    "prognosis",
    "prevention",
)

RETRIEVAL_QUALITY_STOPWORDS = {
    "a",
    "anh",
    "b",
    "bác",
    "bạn",
    "bệnh",
    "bị",
    "buổi",
    "các",
    "cảm",
    "chi",
    "chị",
    "cho",
    "chưa",
    "có",
    "cơn",
    "của",
    "cùng",
    "dấu",
    "do",
    "gặp",
    "gì",
    "gồm",
    "hay",
    "hiện",
    "hỏi",
    "kèm",
    "không",
    "khi",
    "là",
    "lên",
    "mắc",
    "một",
    "nào",
    "này",
    "nên",
    "nhân",
    "như",
    "những",
    "nếu",
    "phải",
    "qua",
    "quá",
    "sau",
    "sẽ",
    "sinh",
    "sử",
    "thể",
    "thì",
    "thực",
    "thuộc",
    "tiền",
    "triệu",
    "trong",
    "từng",
    "tư",
    "và",
    "về",
    "vùng",
    "vui",
    "với",
    "xin",
}
CLINIC_STRUCTURAL_CATEGORIES = {"user_role", "capability", "content_list", "route"}

MEDICAL_INTENT_RELATION_HINTS: dict[str, list[str]] = {
    "treatment": [
        "indication",
        "off-label use",
        "contraindication",
        "drug_effect",
        "drug_drug",
    ],
    "dosage": ["indication", "off-label use", "contraindication", "drug_drug"],
    "procedure": ["indication", "contraindication"],
    "diagnosis": [
        "disease_phenotype_positive",
        "disease_phenotype_negative",
        "disease_disease",
        "disease_protein",
    ],
    "definition": ["disease_disease", "disease_protein", "disease_phenotype_positive"],
    "prevention": ["contraindication", "exposure_disease", "drug_effect"],
    "follow_up": ["disease_disease", "disease_protein"],
    "prognosis": ["disease_disease", "disease_protein"],
    "emergency": ["contraindication", "indication", "drug_drug"],
    "general": [
        "indication",
        "contraindication",
        "off-label use",
        "disease_phenotype_positive",
        "disease_disease",
        "disease_protein",
        "drug_effect",
    ],
}
MEDICAL_INTENT_QUERY_SUFFIXES: dict[str, str] = {
    "treatment": "treatment drugs",
    "dosage": "dosage",
    "diagnosis": "diagnosis tests",
    "definition": "definition",
    "procedure": "procedure",
    "prevention": "prevention",
    "follow_up": "follow up",
    "prognosis": "prognosis",
    "emergency": "emergency management",
    "general": "overview",
}
MEDICAL_INTENT_UMLS_RELATION_HINTS: dict[str, set[str]] = {
    "treatment": {"may_be_treated_by", "has_contraindicated_drug"},
    "dosage": {"may_be_treated_by", "has_contraindicated_drug"},
    "prevention": {"may_be_prevented_by", "has_contraindicated_drug"},
    "emergency": {"may_be_treated_by", "has_contraindicated_drug"},
    "diagnosis": {
        "clinically_associated_with",
        "manifestation_of",
        "associated_with",
        "co-occurs_with",
    },
}
MEDICAL_QUERY_STOPWORDS = {
    "what",
    "which",
    "who",
    "when",
    "where",
    "why",
    "how",
    "is",
    "are",
    "the",
    "a",
    "an",
    "about",
    "overview",
    "definition",
    "treatment",
    "drugs",
    "drug",
    "therapy",
    "management",
    "diagnosis",
    "diagnostic",
    "tests",
    "test",
    "dosage",
    "dose",
    "procedure",
    "prevention",
    "follow",
    "up",
    "prognosis",
    "emergency",
}
FOLLOW_UP_QUERY_MARKERS = (
    "còn",
    "thế còn",
    "vậy còn",
    "cái đó",
    "điều đó",
    "nó",
    "loại đó",
    "thuốc đó",
    "bệnh đó",
    "tình trạng đó",
    "như vậy",
    "trường hợp đó",
    "bao lâu",
    "bao nhiêu",
    "được không",
    "có sao không",
    "tiếp theo",
)

AMBIGUOUS_FALLBACK = (
    "Có vẻ tôi chưa hiểu câu hỏi của bạn lắm. Có phải bạn đang muốn hỏi về dịch vụ gì của A* Care Clinic đúng không ạ? "
    "Vậy bạn cần mình tư vấn cho bạn không?"
)
GREETING_RESPONSE = (
    "Xin chào! Tôi là trợ lý ảo của phòng khám A* Care. "
    "Tôi có thể hỗ trợ giải đáp thắc mắc về sức khỏe, tư vấn chuyên khoa và dịch vụ của phòng khám. "
    "Bạn đang cần hỗ trợ gì ạ?"
)
IDENTITY_RESPONSE = (
    "Tôi là trợ lý ảo của phòng khám A* Care. "
    "Tôi hỗ trợ giải đáp thắc mắc sức khỏe, tư vấn chuyên khoa và dịch vụ của phòng khám một cách ngắn gọn, rõ ràng."
)
CLINIC_INTRO_RESPONSE = (
    "A* Care Clinic hiện có các chuyên khoa như Nội tổng quát, Tim mạch, Xét nghiệm, Chẩn đoán hình ảnh, Nội khoa, Nhi, Da liễu và Nhãn khoa. "
    "Tôi cũng có thể tư vấn nhanh các dịch vụ như khám tổng quát, xét nghiệm máu, siêu âm, khám da liễu và khám mắt nếu bạn cần."
)
INSUFFICIENT_INFO_RESPONSE = (
    "Hiện tại tôi chưa có đủ thông tin để trả lời chính xác. "
    "Bạn có thể cho tôi biết rõ hơn triệu chứng, dịch vụ hoặc chuyên khoa bạn đang quan tâm không?"
)
FORBIDDEN_META_PATTERNS = (
    r"dựa trên ngữ cảnh[^.!\n]*",
    r"theo tài liệu[^.!\n]*",
    r"trong đồ thị hiện tại[^.!\n]*",
    r"dựa vào thông tin được cung cấp[^.!\n]*",
    r"tôi đã tìm kiếm[^.!\n]*",
    r"current graph context[^.!\n]*",
    r"graph result\s*\d+[^.!\n]*",
    r"graph facts?[^.!\n]*",
    r"source\s*\d+[^.!\n]*",
    r"section:\s*[^.!\n]*",
    r"category:\s*[^.!\n]*",
)
CHAT_RETRIEVE_TOP_K = 5
CHAT_ANSWER_TOP_K = 3


@app.on_event("startup")
def startup() -> None:
    graph_store.ensure_schema()
    graph_store.ensure_umls_schema()
    umls_graph_store.ensure_umls_schema()
    if archive_store is not None:
        archive_store.ensure_schema()


@app.on_event("shutdown")
async def shutdown() -> None:
    if history_store is not None:
        await history_store.close()
    graph_store.close()
    umls_graph_store.close()


@app.get("/health")
def health() -> dict:
    return {
        "ok": graph_store.ping(),
        "neo4j_uri": settings.NEO4J_URI,
        "vector_backend": "neo4j_core_kg",
        "tts_enabled": settings.ENABLE_TTS,
        "asr_enabled": settings.ENABLE_ASR,
        "chat_history_enabled": history_store is not None,
        "chat_history_max_turns": settings.CHAT_HISTORY_MAX_TURNS,
        "longterm_memory_enabled": settings.ENABLE_LONGTERM_MEMORY,
        "intent_router": "rule_based_local",
    }


@app.get("/health/components")
def health_components() -> dict:
    return {
        "reranker_enabled": reranker.enabled,
        "tts_enabled": settings.ENABLE_TTS,
        "asr_enabled": settings.ENABLE_ASR,
        "chat_history_enabled": history_store is not None,
        "chat_history_max_turns": settings.CHAT_HISTORY_MAX_TURNS,
        "chat_archive_enabled": archive_store is not None,
        "longterm_memory_enabled": settings.ENABLE_LONGTERM_MEMORY,
        "intent_router": "rule_based_local",
    }


def _search_terms(
    query: str, entities: list[str], canonical_entities: list[str]
) -> list[str]:
    pieces: list[str] = []
    pieces.extend(canonical_entities)
    pieces.extend(entities)
    pieces.extend(part for part in re.split(r"[^\w/+-]+", query) if len(part) >= 4)
    return list(
        dict.fromkeys(term.strip().lower() for term in pieces if term and term.strip())
    )


def _rewrite_query_for_retrieval(query: str) -> str:
    normalized = (query or "").strip()
    if not normalized:
        return ""
    if not llm_client.enabled:
        return normalized

    try:
        rewritten = llm_client.rewrite_query_for_retrieval(normalized)
        return rewritten or normalized
    except Exception as exc:
        logger.warning(
            "Retrieval query rewrite failed, falling back to original query: %s", exc
        )
        return normalized


def _merge_unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(item.strip() for item in values if item and item.strip()))


def _effective_medical_routed(
    original_routed: object, rewritten_routed: object
) -> object:
    original_intent = getattr(
        getattr(original_routed, "intent", None), "value", "general"
    )
    effective_intent = getattr(original_routed, "intent", None)
    effective_sections = list(
        getattr(original_routed, "target_section_types", []) or []
    )
    if (
        original_intent == "general"
        and getattr(rewritten_routed, "intent", None) is not None
    ):
        effective_intent = getattr(rewritten_routed, "intent", None)
        effective_sections = list(
            getattr(rewritten_routed, "target_section_types", []) or []
        )

    canonical_entities = _merge_unique(
        [
            *list(getattr(original_routed, "canonical_entities", []) or []),
            *list(getattr(rewritten_routed, "canonical_entities", []) or []),
        ]
    )
    topic_terms = _merge_unique(
        [
            *list(getattr(original_routed, "entities", []) or []),
            *list(getattr(rewritten_routed, "entities", []) or []),
        ]
    )
    return SimpleNamespace(
        entities=topic_terms,
        canonical_entities=canonical_entities,
        intent=effective_intent,
        target_section_types=effective_sections,
        confidence=max(
            float(getattr(original_routed, "confidence", 0.0) or 0.0),
            float(getattr(rewritten_routed, "confidence", 0.0) or 0.0),
        ),
    )


def _build_medical_retrieval_query(
    query: str, routed: object, rewrite_query: bool = True
) -> tuple[str, str]:
    if not rewrite_query:
        return query.strip(), "disabled_original_query"

    canonical_entities = [
        entity
        for entity in list(getattr(routed, "canonical_entities", []) or [])
        if entity not in CLINIC_CANONICAL_ENTITIES
    ]
    intent_value = getattr(getattr(routed, "intent", None), "value", "general")
    if canonical_entities:
        suffix = MEDICAL_INTENT_QUERY_SUFFIXES.get(
            intent_value, MEDICAL_INTENT_QUERY_SUFFIXES["general"]
        )
        query_parts = canonical_entities[:2]
        if suffix:
            query_parts.append(suffix)
        return " ".join(query_parts).strip(), "canonical_intent_template"

    return _rewrite_query_for_retrieval(query), "llm_query_rewrite"


def _medical_anchor_terms(
    retrieval_query: str, original_routed: object, rewritten_routed: object
) -> list[str]:
    terms = _merge_unique(
        [
            *[
                entity.lower()
                for entity in list(
                    getattr(original_routed, "canonical_entities", []) or []
                )
                if entity not in CLINIC_CANONICAL_ENTITIES
            ],
            *[
                entity.lower()
                for entity in list(
                    getattr(rewritten_routed, "canonical_entities", []) or []
                )
                if entity not in CLINIC_CANONICAL_ENTITIES
            ],
        ]
    )
    if terms:
        return terms[:8]

    for candidate in (
        list(getattr(rewritten_routed, "entities", []) or []),
        list(getattr(original_routed, "entities", []) or []),
    ):
        filtered = _merge_unique(
            [
                entity.lower()
                for entity in candidate
                if len(entity) >= 3 and entity.lower() not in MEDICAL_QUERY_STOPWORDS
            ]
        )
        if filtered:
            return filtered[:8]

    return _merge_unique(
        [
            part.lower()
            for part in re.split(r"[^\w/+-]+", retrieval_query)
            if len(part) >= 3 and part.lower() not in MEDICAL_QUERY_STOPWORDS
        ]
    )[:8]


def _filter_umls_relation_rows(
    relation_rows: list[dict], intent_value: str, has_definition_rows: bool
) -> list[dict]:
    if intent_value == "definition" and has_definition_rows:
        return []

    allowed = MEDICAL_INTENT_UMLS_RELATION_HINTS.get(intent_value)
    if not allowed:
        return relation_rows

    filtered = [
        row
        for row in relation_rows
        if str(row.get("relation_type") or "").lower() in allowed
    ]
    return filtered or relation_rows


def _medical_candidate_bonus(row: dict, intent_value: str) -> float:
    section_type = str(row.get("section_type") or "").strip().lower()
    category = str(row.get("category") or "").strip().lower()

    if intent_value == "definition":
        if section_type == "definition":
            return 450.0
        if section_type == "semantic type":
            return 220.0
        if section_type in {
            "disease_protein",
            "disease_phenotype_positive",
            "disease_disease",
            "contraindication",
            "indication",
        }:
            return -160.0
        if category == "umls_concept":
            return -80.0

    if intent_value in {"treatment", "dosage", "emergency"}:
        if section_type in {"indication", "may_be_treated_by"}:
            return 220.0
        if section_type == "off-label use":
            return 120.0
        if section_type in {"contraindication", "has_contraindicated_drug"}:
            return -80.0
        if category == "umls_concept":
            return -120.0

    if intent_value == "prevention":
        if section_type == "may_be_prevented_by":
            return 200.0
        if section_type in {"contraindication", "has_contraindicated_drug"}:
            return 20.0
        if category == "umls_concept":
            return -100.0

    if intent_value == "diagnosis":
        if section_type in {
            "disease_phenotype_positive",
            "disease_phenotype_negative",
            "clinically_associated_with",
            "manifestation_of",
        }:
            return 150.0
        if section_type == "disease_protein":
            return 40.0
        if category == "umls_concept":
            return -90.0

    return 0.0


def _apply_medical_candidate_priorities(
    candidates: list[dict], intent_value: str
) -> list[dict]:
    prioritized: list[dict] = []
    for row in candidates:
        bonus = float(row.get("intent_bonus") or 0.0) + _medical_candidate_bonus(
            row, intent_value
        )
        updated = dict(row)
        updated["intent_bonus"] = bonus
        updated["score"] = float(updated.get("score") or 0.0) + bonus
        prioritized.append(updated)
    return prioritized


def _count_keyword_hits(text: str, keywords: tuple[str, ...]) -> int:
    return sum(1 for keyword in keywords if keyword in text)


def _classify_query_domain(query: str, routed: object) -> str:
    normalized = _normalize_question(query)
    canonical_entities = list(getattr(routed, "canonical_entities", []) or [])
    intent_value = getattr(getattr(routed, "intent", None), "value", "general")

    clinic_score = 0
    medical_score = 0

    if any(entity in CLINIC_CANONICAL_ENTITIES for entity in canonical_entities):
        clinic_score += 4
    if any(entity not in CLINIC_CANONICAL_ENTITIES for entity in canonical_entities):
        medical_score += 4

    if _mentions_clinic(normalized):
        clinic_score += 2
    if "trong hệ thống" in normalized or "trên hệ thống" in normalized:
        clinic_score += 3

    clinic_score += _count_keyword_hits(normalized, CLINIC_QUERY_HINTS)
    medical_score += _count_keyword_hits(normalized, MEDICAL_QUERY_HINTS)

    if intent_value != "general":
        medical_score += 1

    return "clinic" if clinic_score > 0 and clinic_score >= medical_score else "medical"


def _rows_to_candidates(
    anchor_rows: list[dict], relation_rows: list[dict]
) -> list[dict]:
    anchor_scores = {
        row["entity_key"]: float(row.get("score") or 0.0) for row in anchor_rows
    }
    candidates: list[dict] = []
    for idx, row in enumerate(relation_rows, start=1):
        neighbors = row.get("neighbors") or []
        if not neighbors:
            continue
        neighbor_preview = ", ".join(
            f"{neighbor['name']} ({neighbor['entity_type']})"
            for neighbor in neighbors[:8]
        )
        candidates.append(
            {
                "chunk_id": idx,
                "title": row["anchor_name"],
                "category": row["anchor_type"],
                "section_title": row["display_relation"],
                "section_type": row["relation_type"],
                "medical_topic": row["anchor_name"],
                "is_low_value": False,
                "content": f"{row['anchor_name']} [{row['anchor_type']}] {row['display_relation']}: {neighbor_preview}",
                "document_id": 0,
                "version_id": 0,
                "score": float(row.get("edge_count") or 0.0)
                + anchor_scores.get(row["anchor_key"], 0.0),
                "entities": neighbors,
            }
        )
    return candidates


def _exact_relation_facts_to_candidates(fact_rows: list[dict]) -> list[dict]:
    candidates: list[dict] = []
    for idx, row in enumerate(fact_rows, start=1):
        source = str(row.get("anchor_name") or "").strip()
        target = str(row.get("neighbor_name") or "").strip()
        relation = str(
            row.get("display_relation") or row.get("relation_type") or ""
        ).strip()
        if not (source and target and relation):
            continue
        candidates.append(
            {
                "chunk_id": idx,
                "title": source,
                "category": row.get("anchor_type"),
                "section_title": relation,
                "section_type": row.get("relation_type"),
                "medical_topic": source,
                "is_low_value": False,
                "content": f"{source} [{row.get('anchor_type')}] {relation}: {target} ({row.get('neighbor_type')})",
                "document_id": 0,
                "version_id": 0,
                "score": 1000.0 + float(row.get("score") or 0.0),
                "intent_bonus": 1000.0,
                "entities": [
                    {
                        "name": target,
                        "entity_type": row.get("neighbor_type"),
                        "direction": row.get("direction"),
                    }
                ],
            }
        )
    return candidates


def _umls_definition_rows_to_candidates(
    anchor_rows: list[dict], definition_rows: list[dict]
) -> list[dict]:
    anchor_scores = {
        row["entity_key"]: float(row.get("score") or 0.0) for row in anchor_rows
    }
    candidates: list[dict] = []
    for idx, row in enumerate(definition_rows, start=1):
        definition = (row.get("definition") or "").strip()
        semantic_types = [item for item in (row.get("semantic_types") or []) if item]
        if semantic_types:
            semantic_text = ", ".join(semantic_types[:5])
            detail = (
                f"{definition} Semantic types: {semantic_text}".strip()
                if definition
                else f"Semantic types: {semantic_text}"
            )
        else:
            detail = definition
        if not detail:
            continue

        candidates.append(
            {
                "chunk_id": idx,
                "title": row["anchor_name"],
                "category": row["anchor_type"],
                "section_title": row["display_relation"],
                "section_type": row["relation_type"],
                "medical_topic": row["anchor_name"],
                "is_low_value": False,
                "content": f"{row['anchor_name']} [{row['anchor_type']}] {row['display_relation']}: {detail}",
                "document_id": 0,
                "version_id": 0,
                "score": anchor_scores.get(row["anchor_key"], 0.0)
                + 2.0
                + float(row.get("edge_count") or 0.0),
                "entities": [],
            }
        )
    return candidates


def _umls_relation_rows_to_candidates(
    anchor_rows: list[dict], relation_rows: list[dict]
) -> list[dict]:
    anchor_scores = {
        row["entity_key"]: float(row.get("score") or 0.0) for row in anchor_rows
    }
    candidates: list[dict] = []
    for idx, row in enumerate(relation_rows, start=1):
        neighbors = row.get("neighbors") or []
        if not neighbors:
            continue
        neighbor_preview = ", ".join(
            f"{neighbor['name']} ({neighbor['entity_type']})"
            for neighbor in neighbors[:8]
        )
        candidates.append(
            {
                "chunk_id": idx,
                "title": row["anchor_name"],
                "category": row["anchor_type"],
                "section_title": row["display_relation"],
                "section_type": row["relation_type"],
                "medical_topic": row["anchor_name"],
                "is_low_value": False,
                "content": f"{row['anchor_name']} [{row['anchor_type']}] {row['display_relation']}: {neighbor_preview}",
                "document_id": 0,
                "version_id": 0,
                "score": anchor_scores.get(row["anchor_key"], 0.0)
                + float(row.get("edge_count") or 0.0),
                "entities": neighbors,
            }
        )
    return candidates


def _rows_to_graph_facts(relation_rows: list[dict], limit: int) -> list[dict]:
    facts: list[dict] = []
    for row in relation_rows:
        for neighbor in row.get("neighbors") or []:
            facts.append(
                {
                    "chunk_id": 0,
                    "source": row["anchor_name"],
                    "source_type": row["anchor_type"],
                    "relation_type": row["relation_type"],
                    "target": neighbor["name"],
                    "target_type": neighbor["entity_type"],
                    "evidence_chunk_id": None,
                    "doc_key": row.get("source_doc") or "kg.csv",
                    "heading": row["display_relation"],
                }
            )
            if len(facts) >= limit:
                return facts
    return facts


def _exact_relation_facts_to_graph_facts(
    fact_rows: list[dict], limit: int
) -> list[dict]:
    facts: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for row in fact_rows:
        source = str(row.get("anchor_name") or "").strip()
        relation = str(
            row.get("display_relation") or row.get("relation_type") or ""
        ).strip()
        target = str(row.get("neighbor_name") or "").strip()
        if not (source and relation and target):
            continue
        key = (source.lower(), relation.lower(), target.lower())
        if key in seen:
            continue
        seen.add(key)
        facts.append(
            {
                "chunk_id": 0,
                "source": source,
                "source_type": row.get("anchor_type"),
                "relation_type": row.get("relation_type"),
                "target": target,
                "target_type": row.get("neighbor_type"),
                "evidence_chunk_id": None,
                "doc_key": row.get("source_doc") or "kg.csv",
                "heading": relation,
                "direction": row.get("direction"),
                "score": float(row.get("score") or 0.0),
            }
        )
        if len(facts) >= limit:
            return facts
    return facts


def _umls_rows_to_graph_facts(relation_rows: list[dict], limit: int) -> list[dict]:
    facts: list[dict] = []
    for row in relation_rows:
        for neighbor in row.get("neighbors") or []:
            facts.append(
                {
                    "chunk_id": 0,
                    "source": row["anchor_name"],
                    "source_type": row["anchor_type"],
                    "relation_type": row["relation_type"],
                    "target": neighbor["name"],
                    "target_type": neighbor["entity_type"],
                    "evidence_chunk_id": None,
                    "doc_key": row.get("source_doc") or "UMLS",
                    "heading": row["display_relation"],
                }
            )
            if len(facts) >= limit:
                return facts
    return facts


def _materialize_hits(candidates: list[dict]) -> list[RetrieveHit]:
    hits: list[RetrieveHit] = []
    for idx, row in enumerate(candidates, start=1):
        normalized = dict(row)
        normalized["chunk_id"] = idx
        hits.append(RetrieveHit(**normalized))
    return hits


def _build_retrieve_response(
    *,
    original_query: str,
    retrieval_query: str,
    top_k: int,
    query_domain: str,
    backend: str,
    routed: object,
    candidates: list[dict],
    graph_facts: list[dict],
    retrieval_meta: dict,
) -> RetrieveResponse:
    return RetrieveResponse(
        query=retrieval_query,
        top_k=top_k,
        results=_materialize_hits(candidates),
        graph_facts=graph_facts,
        retrieval_meta={
            "backend": backend,
            "vector_index": None,
            "embed_model": None,
            "rerank_model": settings.RERANK_MODEL,
            "candidate_multiplier": settings.GRAPHRAG_CANDIDATE_MULTIPLIER,
            "rerank_top_n": settings.GRAPHRAG_RERANK_TOP_N,
            "topic_terms": list(getattr(routed, "entities", []) or []),
            "canonical_entities": list(getattr(routed, "canonical_entities", []) or []),
            "intent": getattr(getattr(routed, "intent", None), "value", "general"),
            "target_section_types": [
                section.value
                for section in (getattr(routed, "target_section_types", []) or [])
            ],
            "strict_topic_filter": bool(
                getattr(routed, "canonical_entities", []) or []
            ),
            "original_query": original_query,
            "retrieval_query": retrieval_query,
            "retrieval_query_language": "en" if query_domain == "medical" else "vi",
            "query_domain": query_domain,
            **retrieval_meta,
        },
    )


def _retrieve_clinic(req: RetrieveRequest, routed: object) -> RetrieveResponse:
    retrieval_query = req.query.strip()
    search_terms = _search_terms(
        retrieval_query, routed.entities, routed.canonical_entities
    )
    anchor_rows = graph_store.find_anchor_entities(
        search_terms,
        limit=max(req.top_k * 3, settings.GRAPHRAG_TOP_K * 2),
        include_prefixes=["clinic:"],
    )
    relation_rows = graph_store.fetch_relation_groups(
        anchor_keys=[row["entity_key"] for row in anchor_rows],
        allowed_relations=GENERAL_CLINIC_RELATION_HINTS,
        limit=max(
            req.top_k * settings.GRAPHRAG_CANDIDATE_MULTIPLIER,
            settings.GRAPHRAG_MAX_GRAPH_EDGES,
        ),
    )
    candidates = _rows_to_candidates(anchor_rows, relation_rows)
    reranked = reranker.rerank(retrieval_query, candidates, req.top_k)
    graph_facts = _rows_to_graph_facts(relation_rows, settings.GRAPHRAG_MAX_GRAPH_EDGES)
    return _build_retrieve_response(
        original_query=req.query,
        retrieval_query=retrieval_query,
        top_k=req.top_k,
        query_domain="clinic",
        backend="neo4j_clinic_graph",
        routed=routed,
        candidates=reranked,
        graph_facts=graph_facts,
        retrieval_meta={
            "topic_document_ids": [],
            "anchor_entities": anchor_rows,
            "relation_filters": GENERAL_CLINIC_RELATION_HINTS,
            "source_mix": ["clinic_graph"],
        },
    )


def _retrieve_medical(
    req: RetrieveRequest, original_routed: object
) -> RetrieveResponse:
    retrieval_query, rewrite_strategy = _build_medical_retrieval_query(
        req.query,
        original_routed,
        rewrite_query=req.rewrite_query,
    )
    rewritten_routed = router.route(retrieval_query)
    routed = _effective_medical_routed(original_routed, rewritten_routed)
    search_terms = _medical_anchor_terms(
        retrieval_query, original_routed, rewritten_routed
    )
    intent_value = getattr(getattr(routed, "intent", None), "value", "general")

    exact_anchor_rows = graph_store.find_entities_mentioned_in_text(
        req.query,
        limit=max(req.top_k * 3, settings.GRAPHRAG_TOP_K * 2),
        exclude_prefixes=["clinic:"],
    )
    exact_fact_rows = graph_store.fetch_ranked_relation_facts(
        anchor_keys=[row["entity_key"] for row in exact_anchor_rows],
        query_text=req.query,
        limit=max(
            req.top_k * settings.GRAPHRAG_CANDIDATE_MULTIPLIER,
            settings.GRAPHRAG_MAX_GRAPH_EDGES * 2,
        ),
    )
    exact_candidates = _exact_relation_facts_to_candidates(exact_fact_rows)

    core_anchor_rows = graph_store.find_anchor_entities(
        search_terms,
        limit=max(req.top_k * 3, settings.GRAPHRAG_TOP_K * 2),
        exclude_prefixes=["clinic:"],
    )
    if exact_anchor_rows:
        merged_anchor_rows: dict[str, dict] = {}
        for row in exact_anchor_rows + core_anchor_rows:
            key = str(row.get("entity_key") or "")
            if not key:
                continue
            current = merged_anchor_rows.get(key)
            if current is None or float(row.get("score") or 0.0) > float(
                current.get("score") or 0.0
            ):
                merged_anchor_rows[key] = row
        core_anchor_rows = list(merged_anchor_rows.values())

    medical_relations = MEDICAL_INTENT_RELATION_HINTS.get(
        intent_value, MEDICAL_INTENT_RELATION_HINTS["general"]
    )
    core_relation_rows = graph_store.fetch_relation_groups(
        anchor_keys=[row["entity_key"] for row in core_anchor_rows],
        allowed_relations=medical_relations,
        limit=max(
            req.top_k * settings.GRAPHRAG_CANDIDATE_MULTIPLIER,
            settings.GRAPHRAG_MAX_GRAPH_EDGES,
        ),
    )
    core_candidates = _rows_to_candidates(core_anchor_rows, core_relation_rows)

    try:
        umls_anchor_rows = umls_graph_store.find_umls_concepts(
            search_terms,
            limit=max(req.top_k * 2, settings.GRAPHRAG_TOP_K),
        )
        umls_definition_rows = umls_graph_store.fetch_umls_definition_rows(
            anchor_cuis=[row["entity_key"] for row in umls_anchor_rows],
            limit=max(req.top_k, 3),
        )
        umls_relation_rows = umls_graph_store.fetch_umls_relation_groups(
            anchor_cuis=[row["entity_key"] for row in umls_anchor_rows],
            limit=max(req.top_k * 6, 12),
        )
    except Exception as exc:
        logger.warning(
            "UMLS retrieval failed, falling back to core medical graph only: %s", exc
        )
        umls_anchor_rows = []
        umls_definition_rows = []
        umls_relation_rows = []

    if intent_value not in {"definition", "general"}:
        umls_definition_rows = []
    umls_relation_rows = _filter_umls_relation_rows(
        umls_relation_rows,
        intent_value=intent_value,
        has_definition_rows=bool(umls_definition_rows),
    )

    umls_candidates = _umls_definition_rows_to_candidates(
        umls_anchor_rows, umls_definition_rows
    )
    umls_candidates.extend(
        _umls_relation_rows_to_candidates(umls_anchor_rows, umls_relation_rows)
    )

    all_candidates = _apply_medical_candidate_priorities(
        exact_candidates + core_candidates + umls_candidates, intent_value
    )
    reranked = reranker.rerank(
        retrieval_query,
        all_candidates,
        max(req.top_k * 4, settings.GRAPHRAG_RERANK_TOP_N),
    )
    reranked.sort(
        key=lambda item: (
            float(item.get("intent_bonus") or 0.0),
            float(item.get("rerank_score") or 0.0),
            float(item.get("score") or 0.0),
        ),
        reverse=True,
    )
    reranked = reranked[: req.top_k]
    graph_facts = _exact_relation_facts_to_graph_facts(
        exact_fact_rows, settings.GRAPHRAG_MAX_GRAPH_EDGES
    )
    remaining_facts = max(settings.GRAPHRAG_MAX_GRAPH_EDGES - len(graph_facts), 0)
    if remaining_facts > 0:
        graph_facts.extend(_rows_to_graph_facts(core_relation_rows, remaining_facts))
    remaining_facts = max(settings.GRAPHRAG_MAX_GRAPH_EDGES - len(graph_facts), 0)
    if remaining_facts > 0:
        graph_facts.extend(
            _umls_rows_to_graph_facts(umls_relation_rows, remaining_facts)
        )

    return _build_retrieve_response(
        original_query=req.query,
        retrieval_query=retrieval_query,
        top_k=req.top_k,
        query_domain="medical",
        backend="neo4j_core_kg+umls",
        routed=routed,
        candidates=reranked,
        graph_facts=graph_facts,
        retrieval_meta={
            "topic_document_ids": [],
            "exact_anchor_entities": exact_anchor_rows,
            "exact_relation_fact_count": len(exact_fact_rows),
            "anchor_entities": core_anchor_rows,
            "umls_anchor_entities": umls_anchor_rows,
            "relation_filters": medical_relations,
            "source_mix": ["exact_medical_graph", "medical_graph", "umls"],
            "rewrite_strategy": rewrite_strategy,
            "anchor_search_terms": search_terms,
        },
    )


def _session_id(value: str | None) -> str:
    cleaned = (value or "").strip()
    return cleaned or uuid4().hex


def _normalize_identity_id(value: str | None) -> str:
    normalized = re.sub(r"\s+", "_", (value or "").strip().lower())
    normalized = re.sub(r"[^a-z0-9:_-]+", "_", normalized)
    normalized = re.sub(r"_+", "_", normalized).strip("_:-")
    return normalized[:160]


def _fallback_identity_id(session_id: str) -> str:
    normalized_session = _normalize_identity_id(session_id) or "anonymous"
    return f"guest_session:{normalized_session}"


async def _resolve_identity_id(
    requested_identity_id: str | None,
    session_id: str,
) -> tuple[str, str]:
    normalized_requested = _normalize_identity_id(requested_identity_id)
    stored_identity_id = (
        await history_store.get_identity(session_id)
        if history_store is not None
        else None
    )

    if normalized_requested:
        resolution_mode = "request_identity"
        if (
            stored_identity_id
            and stored_identity_id != normalized_requested
            and history_store is not None
        ):
            logger.warning(
                "Session %s rebound from identity %s to %s; clearing short-term history",
                session_id,
                stored_identity_id,
                normalized_requested,
            )
            await history_store.clear_messages(session_id)
            resolution_mode = "request_identity_rebind"
        if history_store is not None:
            await history_store.bind_identity(session_id, normalized_requested)
        return normalized_requested, resolution_mode

    normalized_stored = _normalize_identity_id(stored_identity_id)
    if normalized_stored:
        return normalized_stored, "redis_session_binding"

    fallback_identity_id = _fallback_identity_id(session_id)
    if history_store is not None:
        await history_store.bind_identity(session_id, fallback_identity_id)
    return fallback_identity_id, "guest_session_fallback"


def _normalize_question(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _keyword_tokens(value: str) -> list[str]:
    normalized = _normalize_question(value)
    if not normalized:
        return []

    tokens: list[str] = []
    seen: set[str] = set()
    for token in re.findall(r"\w+", normalized, flags=re.UNICODE):
        if len(token) < 2 or token.isdigit():
            continue
        if token in RETRIEVAL_QUALITY_STOPWORDS:
            continue
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return tokens


def _evaluate_retrieval_quality(
    *,
    question: str,
    effective_retrieval_question: str,
    answer_hits: list[RetrieveHit],
    retrieval_meta: dict,
) -> dict:
    if not settings.RETRIEVAL_FALLBACK_ENABLED or not answer_hits:
        return {
            "should_fallback": False,
            "reason": None,
            "query_keywords": [],
            "matched_keywords": [],
            "keyword_overlap": 1.0,
        }

    keyword_inputs = [
        question,
        effective_retrieval_question,
        str(retrieval_meta.get("retrieval_query") or ""),
    ]
    query_keywords: list[str] = []
    seen_keywords: set[str] = set()
    for item in keyword_inputs:
        for token in _keyword_tokens(item):
            if token in seen_keywords:
                continue
            seen_keywords.add(token)
            query_keywords.append(token)

    if len(query_keywords) < settings.RETRIEVAL_FALLBACK_MIN_KEYWORDS:
        return {
            "should_fallback": False,
            "reason": None,
            "query_keywords": query_keywords,
            "matched_keywords": [],
            "keyword_overlap": 1.0,
        }

    hit_fragments: list[str] = []
    for hit in answer_hits:
        entity_names = " ".join(
            str(entity.get("name") or "")
            for entity in (hit.entities or [])
            if entity.get("name")
        )
        hit_fragments.append(
            " ".join(
                filter(
                    None,
                    [
                        hit.title,
                        hit.section_title,
                        hit.medical_topic,
                        hit.content,
                        entity_names,
                    ],
                )
            )
        )
    hit_text = _normalize_question(" ".join(hit_fragments))
    structural_hit_count = sum(
        1
        for hit in answer_hits
        if (hit.category or "").strip().lower() in CLINIC_STRUCTURAL_CATEGORIES
    )
    matched_keywords = [token for token in query_keywords if token in hit_text]
    overlap = len(matched_keywords) / max(len(query_keywords), 1)
    medical_hint_count = _count_keyword_hits(
        _normalize_question(question), MEDICAL_QUERY_HINTS
    )
    exact_relation_fact_count = int(retrieval_meta.get("exact_relation_fact_count") or 0)
    is_clinic_domain = (
        str(retrieval_meta.get("query_domain") or "").strip().lower() == "clinic"
    )
    is_medical_domain = (
        str(retrieval_meta.get("query_domain") or "").strip().lower() == "medical"
    )
    has_structural_mismatch = (
        is_clinic_domain
        and medical_hint_count >= 2
        and structural_hit_count == len(answer_hits)
    )
    has_medical_low_overlap = (
        is_medical_domain
        and exact_relation_fact_count == 0
        and overlap < settings.RETRIEVAL_FALLBACK_MIN_OVERLAP
    )

    should_fallback = has_structural_mismatch or has_medical_low_overlap
    reason = None
    if has_structural_mismatch:
        reason = "low_retrieval_overlap_structural_clinic_hits"
    elif has_medical_low_overlap:
        reason = "low_retrieval_overlap_medical_hits"

    return {
        "should_fallback": should_fallback,
        "reason": reason,
        "query_keywords": query_keywords,
        "matched_keywords": matched_keywords,
        "keyword_overlap": round(overlap, 4),
        "medical_hint_count": medical_hint_count,
        "structural_hit_count": structural_hit_count,
        "exact_relation_fact_count": exact_relation_fact_count,
    }


def _needs_history_resolution(question: str) -> bool:
    normalized = _normalize_question(question)
    if not normalized:
        return False

    if any(marker in normalized for marker in FOLLOW_UP_QUERY_MARKERS):
        return True

    words = [item for item in re.split(r"\s+", normalized) if item]
    return len(words) <= 6


def _history_for_followup_rewrite(
    history_messages: list[object], *, max_messages: int = 6, max_chars: int = 1600
) -> list[dict[str, str]]:
    selected = history_messages[-max_messages:]
    serialized: list[dict[str, str]] = []
    total_chars = 0

    for item in reversed(selected):
        role = (getattr(item, "role", "") or "").strip()
        content = (getattr(item, "content", "") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        if total_chars + len(content) > max_chars and serialized:
            break
        serialized.append({"role": role, "content": content})
        total_chars += len(content)

    serialized.reverse()
    return serialized


def _fallback_resolve_followup_question(
    question: str, history_messages: list[object]
) -> tuple[str, str]:
    previous_user_question = next(
        (
            (getattr(item, "content", "") or "").strip()
            for item in reversed(history_messages)
            if (getattr(item, "role", "") or "").strip() == "user"
            and (getattr(item, "content", "") or "").strip()
        ),
        "",
    )
    if previous_user_question:
        return (
            f"{previous_user_question}\n{question.strip()}".strip(),
            "previous_user_fallback",
        )
    return question.strip(), "original_question"


def _resolve_retrieval_question_with_history(
    question: str, history_messages: list[object]
) -> tuple[str, str]:
    normalized = (question or "").strip()
    if not normalized or not history_messages:
        return normalized, "original_question"

    if not _needs_history_resolution(normalized):
        return normalized, "original_question"

    history_payload = _history_for_followup_rewrite(history_messages)
    if not history_payload:
        return normalized, "original_question"

    if llm_client.enabled:
        try:
            rewritten = llm_client.rewrite_followup_question(
                normalized,
                history=history_payload,
            )
            if rewritten:
                return rewritten, "llm_followup_rewrite"
        except Exception as exc:
            logger.warning(
                "Follow-up rewrite failed, falling back to previous user question: %s",
                exc,
            )

    return _fallback_resolve_followup_question(normalized, history_messages)


def _mentions_clinic(query: str) -> bool:
    normalized = _normalize_question(query)
    return any(name in normalized for name in ("a* care", "a-care", "a care", "acare"))


def _is_identity_query(query: str) -> bool:
    normalized = _normalize_question(query)
    return any(
        phrase in normalized
        for phrase in (
            "bạn là ai",
            "em là ai",
            "ai vậy",
            "giới thiệu về bạn",
            "giới thiệu bản thân",
        )
    )


def _is_greeting_query(query: str) -> bool:
    normalized = _normalize_question(query)
    simplified = re.sub(r"[!,.?]+", "", normalized).strip()
    return simplified in {
        "xin chào",
        "chào",
        "hello",
        "hi",
        "helo",
    } or simplified.startswith(("xin chào ", "chào "))


def _is_clinic_intro_query(query: str) -> bool:
    normalized = _normalize_question(query)
    if not _mentions_clinic(normalized):
        return False
    return any(
        phrase in normalized
        for phrase in (
            "giới thiệu",
            "dịch vụ",
            "chuyên khoa",
            "phòng khám có gì",
            "phòng khám làm gì",
            "a care có gì",
            "a-care có gì",
        )
    )


def _is_ambiguous_query(query: str) -> bool:
    normalized = _normalize_question(query)
    compact = re.sub(r"\s+", "", normalized)
    if compact in {
        "hhh",
        "uia",
        "alo",
        "ê",
        "e",
        "ơ",
        "uh",
        "umm",
        "ok",
        "...",
        "....",
    }:
        return True
    if re.fullmatch(r"(ha|he|hi|h|a|ơ|ê|u|k){1,4}", compact):
        return True
    return bool(compact) and len(compact) <= 2


def _format_reference_context(hit: RetrieveHit) -> str:
    parts: list[str] = []
    if hit.title:
        parts.append(f"Chủ đề: {hit.title}")
    if hit.category:
        parts.append(f"Nhóm thông tin: {hit.category}")
    if hit.section_title:
        parts.append(f"Nội dung liên quan: {hit.section_title}")
    if hit.content:
        parts.append(f"Chi tiết: {hit.content}")
    return "\n".join(parts)


def _format_reference_contexts(hits: list[RetrieveHit]) -> str:
    blocks: list[str] = []
    for idx, hit in enumerate(hits, start=1):
        blocks.append(f"Thông tin tham chiếu {idx}:\n{_format_reference_context(hit)}")
    return "\n\n".join(blocks)


MAX_SPEECH_ANSWER_CHARS = 520


def _truncate_at_word_boundary(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rsplit(" ", 1)[0] or text[:max_chars]
    return clipped.rstrip(" ,;:-") + "."


def _truncate_sentences(
    text: str,
    max_sentences: int = 3,
    max_chars: int = MAX_SPEECH_ANSWER_CHARS,
) -> str:
    pieces = [
        piece.strip()
        for piece in re.findall(r"[^.!?\n]+[.!?]?", text.strip())
        if piece.strip()
    ]
    kept: list[str] = []
    for piece in pieces:
        if len(kept) >= max_sentences:
            break
        candidate = " ".join([*kept, piece]).strip()
        if kept and len(candidate) > max_chars:
            break
        kept.append(piece)

    shortened = " ".join(kept).strip() or text.strip()
    shortened = _truncate_at_word_boundary(shortened, max_chars)
    if shortened and shortened[-1] not in ".!?":
        shortened += "."
    return shortened


def _sanitize_answer(answer: str) -> str:
    cleaned = (answer or "").strip()
    for pattern in FORBIDDEN_META_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[#`\[\]_]+", " ", cleaned)
    cleaned = re.sub(r"\*{2,}", " ", cleaned)
    cleaned = re.sub(
        r"\b(Source|Section|Category)\b\s*:?", " ", cleaned, flags=re.IGNORECASE
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;:-")
    cleaned = _truncate_sentences(cleaned, max_sentences=3)
    if not cleaned:
        return INSUFFICIENT_INFO_RESPONSE
    return cleaned


def _extract_and_store_memory_facts(
    *,
    identity_id: str,
    session_id: str,
    question: str,
    answer: str,
) -> None:
    if not settings.ENABLE_LONGTERM_MEMORY or not llm_client.enabled:
        return

    normalized_answer = _sanitize_answer(answer)
    if not normalized_answer or normalized_answer == INSUFFICIENT_INFO_RESPONSE:
        return

    try:
        facts = llm_client.extract_memory_facts(
            question=question,
            answer=normalized_answer,
            max_facts=settings.MEMORY_FACT_MAX_FACTS,
        )
        if not facts:
            return
        graph_store.upsert_memory_facts(
            identity_id=identity_id,
            session_id=session_id,
            facts=facts,
        )
    except Exception as exc:
        logger.warning("Long-term memory extraction failed: %s", exc)


async def _build_chat_response(
    *,
    answer: str,
    req: ChatRequest,
    resolved_session_id: str,
    resolved_identity_id: str,
    background_tasks: BackgroundTasks,
    citations: list[ChatCitation] | None = None,
    retrieval_meta: dict | None = None,
    graph_facts: list[dict] | None = None,
    safety: dict | None = None,
    mode: str = "grounded_answer",
) -> ChatResponse:
    answer, medical_safety_filters = llm_client.enforce_medical_safety(answer)
    cleaned_answer = _sanitize_answer(answer)
    tts_payload = await _maybe_attach_tts(
        answer=cleaned_answer,
        language=req.language or "vi",
        tts_enabled=req.tts_enabled,
        tts_voice_instruct=req.tts_voice_instruct,
    )

    if history_store is not None:
        await history_store.append_messages(
            resolved_session_id,
            [
                ("user", req.question),
                ("assistant", cleaned_answer),
            ],
        )

    if archive_store is not None:
        background_tasks.add_task(
            archive_store.persist_turn,
            session_id=resolved_session_id,
            language=req.language,
            question=req.question,
            answer=cleaned_answer,
            citations=[citation.model_dump() for citation in (citations or [])],
            retrieval_meta=retrieval_meta or {},
            tts=tts_payload,
        )

    if settings.ENABLE_LONGTERM_MEMORY and mode in {"grounded_answer", "direct_answer"}:
        background_tasks.add_task(
            _extract_and_store_memory_facts,
            identity_id=resolved_identity_id,
            session_id=resolved_session_id,
            question=req.question,
            answer=cleaned_answer,
        )

    effective_retrieval_meta = dict(retrieval_meta or {})
    effective_retrieval_meta.setdefault("identity_id", resolved_identity_id)
    if medical_safety_filters:
        effective_retrieval_meta["medical_safety_filters"] = medical_safety_filters
    effective_safety = safety or {
        "red_flag": False,
        "matched_rules": [],
        "requires_handoff": False,
    }
    if medical_safety_filters:
        effective_safety = {
            **effective_safety,
            "requires_handoff": True,
            "medical_safety_filters": medical_safety_filters,
        }

    return ChatResponse(
        mode=mode,
        answer=cleaned_answer,
        session_id=resolved_session_id,
        identity_id=resolved_identity_id,
        citations=citations or [],
        safety=effective_safety,
        graph_facts=graph_facts or [],
        retrieval_meta=effective_retrieval_meta,
        graph={"graph_facts": graph_facts or []},
        tts=tts_payload,
    )


def _json_ready(row: dict) -> dict:
    converted = dict(row)
    for key in ("question_created_at", "answer_created_at", "score_updated_at"):
        value = converted.get(key)
        if value is not None and hasattr(value, "isoformat"):
            converted[key] = value.isoformat()
    return converted


async def _maybe_attach_tts(
    answer: str,
    language: str,
    tts_enabled: bool,
    tts_voice_instruct: str | None,
) -> dict | None:
    if not (tts_enabled and settings.ENABLE_TTS):
        return None

    try:
        normalized_text = _normalize_text_for_tts(answer, language)
        audio_bytes, content_type = await synthesize_tts(
            text=normalized_text,
            voice_instruct=tts_voice_instruct,
            language=language or "vi",
        )
        return {
            "enabled": True,
            "content_type": content_type,
            "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
            "voice_instruct": tts_voice_instruct,
            "normalized_text": normalized_text,
        }
    except Exception as exc:
        return {
            "enabled": False,
            "error": str(exc),
        }


def _normalize_text_for_tts(text: str, language: str) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        return cleaned

    if not llm_client.enabled:
        return cleaned

    try:
        normalized = llm_client.normalize_text_for_tts(
            cleaned, language=language or "vi"
        )
        return normalized or cleaned
    except Exception as exc:
        logger.warning(
            "TTS normalization failed, falling back to original text: %s", exc
        )
        return cleaned


@app.post("/retrieve", response_model=RetrieveResponse)
def retrieve(req: RetrieveRequest) -> RetrieveResponse:
    routed = router.route(req.query)
    forced_query_domain = (req.query_domain or "").strip().lower()
    if forced_query_domain in {"clinic", "medical"}:
        query_domain = forced_query_domain
    else:
        query_domain = _classify_query_domain(req.query, routed)

    if query_domain == "clinic":
        return _retrieve_clinic(req, routed)

    return _retrieve_medical(req, routed)


@app.get("/chat/history", response_model=ChatHistoryResponse)
async def chat_history(session_id: str) -> ChatHistoryResponse:
    resolved_session_id = _session_id(session_id)
    if history_store is None:
        return ChatHistoryResponse(
            enabled=False,
            session_id=resolved_session_id,
            total_messages=0,
            total_tokens=0,
            messages=[],
        )

    messages = await history_store.get_messages(resolved_session_id)
    return ChatHistoryResponse(
        enabled=True,
        session_id=resolved_session_id,
        total_messages=len(messages),
        total_tokens=sum(message.token_count for message in messages),
        messages=[
            ChatHistoryItem(
                role=message.role,
                content=message.content,
                created_at=message.created_at,
                token_count=message.token_count,
            )
            for message in messages
        ],
    )


@app.delete("/chat/history", response_model=ChatHistoryClearResponse)
async def clear_chat_history(
    session_id: str,
    purge_memory: bool = Query(default=True),
) -> ChatHistoryClearResponse:
    resolved_session_id = _session_id(session_id)
    memory_cleanup = {
        "session_found": False,
        "session_fact_links_removed": 0,
        "facts_deleted": 0,
        "identities_deleted": 0,
    }
    if history_store is None:
        if purge_memory:
            memory_cleanup = graph_store.purge_session_memory(
                session_id=resolved_session_id
            )
        return ChatHistoryClearResponse(
            ok=True,
            session_id=resolved_session_id,
            cleared=False,
            memory_purged=purge_memory,
            session_fact_links_removed=memory_cleanup["session_fact_links_removed"],
            memory_facts_deleted=memory_cleanup["facts_deleted"],
            identities_deleted=memory_cleanup["identities_deleted"],
        )

    await history_store.clear_session(resolved_session_id)
    if purge_memory:
        memory_cleanup = graph_store.purge_session_memory(session_id=resolved_session_id)
    return ChatHistoryClearResponse(
        ok=True,
        session_id=resolved_session_id,
        cleared=True,
        memory_purged=purge_memory,
        session_fact_links_removed=memory_cleanup["session_fact_links_removed"],
        memory_facts_deleted=memory_cleanup["facts_deleted"],
        identities_deleted=memory_cleanup["identities_deleted"],
    )


@app.get("/audit/chat-turns", response_model=ChatAuditListResponse)
def chat_audit_turns(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session_id: str | None = Query(default=None, min_length=1, max_length=128),
    rating_status: str | None = Query(default=None, pattern="^(rated|unrated)$"),
) -> ChatAuditListResponse:
    if archive_store is None:
        return ChatAuditListResponse(
            enabled=False, total=0, limit=limit, offset=offset, items=[]
        )

    rows, total = archive_store.list_turns(
        limit=limit,
        offset=offset,
        session_id=session_id,
        rating_status=rating_status,
    )
    return ChatAuditListResponse(
        enabled=True,
        total=total,
        limit=limit,
        offset=offset,
        items=[_json_ready(row) for row in rows],
    )


@app.post(
    "/audit/chat-turns/{assistant_message_id}/score",
    response_model=ChatAuditScoreResponse,
)
def score_chat_audit_turn(
    assistant_message_id: int, req: ChatAuditScoreRequest
) -> ChatAuditScoreResponse:
    if archive_store is None:
        raise HTTPException(status_code=503, detail="Chat archive is not configured")

    try:
        row = archive_store.score_turn(
            assistant_message_id=assistant_message_id,
            score=req.score,
            notes=req.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    updated_at = row.get("updated_at")
    if updated_at is not None and hasattr(updated_at, "isoformat"):
        updated_at = updated_at.isoformat()
    return ChatAuditScoreResponse(
        ok=True,
        assistant_message_id=int(row["assistant_message_id"]),
        session_id=str(row["session_id"]),
        score=float(row["score"]),
        notes=row.get("notes"),
        updated_at=updated_at,
    )


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, background_tasks: BackgroundTasks) -> ChatResponse:
    resolved_session_id = _session_id(req.session_id)
    resolved_identity_id, identity_resolution_mode = await _resolve_identity_id(
        req.identity_id,
        resolved_session_id,
    )
    history_messages = (
        await history_store.get_messages(resolved_session_id)
        if history_store is not None
        else []
    )
    normalized_question = _normalize_question(req.question)
    effective_retrieval_question, history_resolution_mode = (
        _resolve_retrieval_question_with_history(req.question, history_messages)
    )
    current_red_flags = detect_red_flags(req.question)
    if current_red_flags:
        red_flag_payload = build_red_flag_response(req.question, current_red_flags)
        return await _build_chat_response(
            answer=red_flag_payload["answer"],
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
                "history_message_count": len(history_messages),
                "history_resolution_mode": history_resolution_mode,
                "chat_original_question": req.question,
                "chat_effective_retrieval_question": effective_retrieval_question,
                "red_flag_detection_source": "current_question",
            },
            safety=red_flag_payload["safety"],
            mode=red_flag_payload["mode"],
        )

    if _is_identity_query(normalized_question):
        return await _build_chat_response(
            answer=IDENTITY_RESPONSE,
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
            },
            mode="direct_answer",
        )

    if _is_clinic_intro_query(normalized_question):
        return await _build_chat_response(
            answer=CLINIC_INTRO_RESPONSE,
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
            },
            mode="direct_answer",
        )

    if _is_greeting_query(normalized_question):
        return await _build_chat_response(
            answer=GREETING_RESPONSE,
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
            },
            mode="direct_answer",
        )

    if _is_ambiguous_query(normalized_question):
        return await _build_chat_response(
            answer=AMBIGUOUS_FALLBACK,
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
            },
            mode="clarification",
        )

    inferred_red_flags = (
        detect_red_flags(effective_retrieval_question)
        if history_resolution_mode != "original_question"
        else []
    )
    if inferred_red_flags:
        red_flag_payload = build_red_flag_response(
            effective_retrieval_question,
            inferred_red_flags,
        )
        return await _build_chat_response(
            answer=red_flag_payload["answer"],
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
                "history_message_count": len(history_messages),
                "history_resolution_mode": history_resolution_mode,
                "chat_original_question": req.question,
                "chat_effective_retrieval_question": effective_retrieval_question,
                "red_flag_detection_source": "history_resolved_question",
            },
            safety=red_flag_payload["safety"],
            mode=red_flag_payload["mode"],
        )

    high_risk = detect_high_risk_request(req.question)
    if not high_risk and history_resolution_mode != "original_question":
        high_risk = detect_high_risk_request(effective_retrieval_question)
    if high_risk:
        high_risk_payload = build_high_risk_response()
        return await _build_chat_response(
            answer=high_risk_payload["answer"],
            req=req,
            resolved_session_id=resolved_session_id,
            resolved_identity_id=resolved_identity_id,
            background_tasks=background_tasks,
            retrieval_meta={
                "identity_resolution_mode": identity_resolution_mode,
                "history_message_count": len(history_messages),
                "history_resolution_mode": history_resolution_mode,
                "chat_original_question": req.question,
                "chat_effective_retrieval_question": effective_retrieval_question,
                "high_risk_matches": high_risk,
            },
            safety=high_risk_payload["safety"],
            mode=high_risk_payload["mode"],
        )

    if not llm_client.enabled:
        raise HTTPException(
            status_code=503, detail="LLM client is not configured for GraphRAG chat"
        )

    retrieved = retrieve(
        RetrieveRequest(
            query=effective_retrieval_question,
            top_k=CHAT_RETRIEVE_TOP_K,
            identity_id=resolved_identity_id,
        )
    )
    answer_hits = retrieved.results[:CHAT_ANSWER_TOP_K]
    memory_facts = (
        graph_store.find_memory_facts(
            query_text=effective_retrieval_question,
            identity_id=resolved_identity_id,
            limit=settings.MEMORY_FACT_RETRIEVE_LIMIT,
        )
        if settings.ENABLE_LONGTERM_MEMORY
        else []
    )
    token_counter = (
        history_store.token_counter if history_store is not None else fallback_token_counter
    )
    context_bundle = build_budgeted_context(
        token_counter=token_counter,
        reference_context=_format_reference_contexts(answer_hits) if answer_hits else "",
        memory_facts=memory_facts,
        history_messages=history_messages,
        total_budget_tokens=settings.CONTEXT_BUDGET_TOTAL_TOKENS,
        response_reserve_tokens=settings.CONTEXT_BUDGET_RESPONSE_RESERVE_TOKENS,
        max_reference_tokens=settings.CONTEXT_BUDGET_REFERENCE_MAX_TOKENS,
        max_memory_tokens=settings.CONTEXT_BUDGET_MEMORY_MAX_TOKENS,
        max_history_tokens=settings.CONTEXT_BUDGET_HISTORY_MAX_TOKENS,
        recent_turns=settings.CONTEXT_BUDGET_RECENT_TURNS,
    )
    retrieval_quality = _evaluate_retrieval_quality(
        question=req.question,
        effective_retrieval_question=effective_retrieval_question,
        answer_hits=answer_hits,
        retrieval_meta=retrieved.retrieval_meta,
    )

    should_open_domain_fallback = (
        (not answer_hits and not memory_facts)
        or (retrieval_quality["should_fallback"] and not memory_facts)
    )
    if should_open_domain_fallback:
        fallback_reason = (
            retrieval_quality["reason"]
            if retrieval_quality["should_fallback"]
            else "no_retrieval_hits"
        )
        logger.info(
            "Falling back to open-domain LLM answer. reason=%s overlap=%s matched=%s",
            fallback_reason,
            retrieval_quality.get("keyword_overlap"),
            retrieval_quality.get("matched_keywords"),
        )
        try:
            answer, generation_meta = llm_client.answer_open(
                req.question,
                history=[
                    {"role": item.role, "content": item.content}
                    for item in history_messages
                ],
            )
            return await _build_chat_response(
                answer=answer,
                req=req,
                resolved_session_id=resolved_session_id,
                resolved_identity_id=resolved_identity_id,
                background_tasks=background_tasks,
                retrieval_meta={
                    **retrieved.retrieval_meta,
                    **generation_meta,
                    "identity_resolution_mode": identity_resolution_mode,
                    "memory_fact_count": len(memory_facts),
                    "history_message_count": len(history_messages),
                    "history_resolution_mode": history_resolution_mode,
                    "chat_original_question": req.question,
                    "chat_effective_retrieval_question": effective_retrieval_question,
                    "context_budget": context_bundle.meta,
                    "retrieval_quality": retrieval_quality,
                    "fallback_trigger": fallback_reason,
                },
                mode="open_domain_fallback",
            )
        except Exception as exc:
            logger.warning("Open-domain LLM fallback failed: %s", exc)
            return await _build_chat_response(
                answer=INSUFFICIENT_INFO_RESPONSE,
                req=req,
                resolved_session_id=resolved_session_id,
                resolved_identity_id=resolved_identity_id,
                background_tasks=background_tasks,
                retrieval_meta={
                    **retrieved.retrieval_meta,
                    "identity_resolution_mode": identity_resolution_mode,
                    "memory_fact_count": len(memory_facts),
                    "history_message_count": len(history_messages),
                    "history_resolution_mode": history_resolution_mode,
                    "chat_original_question": req.question,
                    "chat_effective_retrieval_question": effective_retrieval_question,
                    "context_budget": context_bundle.meta,
                    "retrieval_quality": retrieval_quality,
                    "fallback_trigger": fallback_reason,
                },
                mode="insufficient_context",
            )

    answer, generation_meta = llm_client.answer_with_metadata(
        req.question,
        context_bundle.combined_context,
        history=None,
        retrieval_meta=retrieved.retrieval_meta,
        graph_facts=retrieved.graph_facts,
    )
    return await _build_chat_response(
        answer=answer,
        req=req,
        resolved_session_id=resolved_session_id,
        resolved_identity_id=resolved_identity_id,
        background_tasks=background_tasks,
        citations=[
            ChatCitation(
                source_id=f"S{idx}",
                chunk_id=hit.chunk_id,
                title=hit.title,
                section_title=hit.section_title,
                category=hit.category,
                content=hit.content,
            )
            for idx, hit in enumerate(answer_hits, start=1)
        ],
        retrieval_meta={
            **retrieved.retrieval_meta,
            "answering_top_k": len(answer_hits),
            "identity_resolution_mode": identity_resolution_mode,
            "memory_fact_count": len(memory_facts),
            "history_message_count": len(history_messages),
            "history_resolution_mode": history_resolution_mode,
            "chat_original_question": req.question,
            "chat_effective_retrieval_question": effective_retrieval_question,
            "context_budget": context_bundle.meta,
            "retrieval_quality": retrieval_quality,
            **generation_meta,
        },
        graph_facts=[
            *retrieved.graph_facts,
            *[
                {
                    "source": "identity_memory",
                    "subject": fact.get("subject"),
                    "predicate": fact.get("predicate"),
                    "object": fact.get("object"),
                    "statement": fact.get("statement"),
                    "identity_id": fact.get("identity_id"),
                    "score": fact.get("score"),
                }
                for fact in memory_facts
            ],
        ],
    )


@app.get("/tts/config", response_model=TTSConfigResponse)
def tts_config() -> TTSConfigResponse:
    return TTSConfigResponse(**get_tts_config())


@app.get("/asr/config", response_model=ASRConfigResponse)
async def asr_config() -> ASRConfigResponse:
    if not settings.ENABLE_ASR:
        return ASRConfigResponse(
            enabled=False, language="vi", supports_recording_upload=False
        )

    try:
        payload = await fetch_asr_remote_config()
        return ASRConfigResponse(**payload)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc


@app.post("/asr/transcribe", response_model=ASRTranscribeResponse)
async def asr_transcribe(
    file: UploadFile = File(...),
    language: str = Form(default="vi"),
) -> ASRTranscribeResponse:
    if not settings.ENABLE_ASR:
        raise HTTPException(status_code=404, detail="ASR extension is disabled")

    try:
        audio_bytes = await file.read()
        payload = await transcribe_asr(
            filename=file.filename or "recording.webm",
            content_type=file.content_type or "audio/webm",
            audio_bytes=audio_bytes,
            language=language,
        )
        return ASRTranscribeResponse(**payload)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc


@app.post("/tts/synthesize")
async def tts_synthesize(req: TTSSynthesizeRequest):
    if not settings.ENABLE_TTS:
        raise HTTPException(status_code=404, detail="TTS extension is disabled")
    try:
        normalized_text = _normalize_text_for_tts(req.text, req.language)
        audio_bytes, content_type = await synthesize_tts(
            text=normalized_text,
            voice_instruct=req.voice_instruct,
            language=req.language,
        )
        return Response(content=audio_bytes, media_type=content_type)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc


@app.post("/tts/test", response_model=TTSTestResponse)
async def tts_test(req: TTSSynthesizeRequest) -> TTSTestResponse:
    if not settings.ENABLE_TTS:
        raise HTTPException(status_code=404, detail="TTS extension is disabled")
    try:
        started = time.perf_counter()
        normalized_text = _normalize_text_for_tts(req.text, req.language)
        synthesis_text = clean_tts_text(normalized_text)
        voice_instruct = (
            req.voice_instruct or get_tts_config()["default_voice_instruct"]
        ).strip()
        audio_bytes, content_type = await synthesize_tts(
            text=normalized_text,
            voice_instruct=req.voice_instruct,
            language=req.language,
        )
        return TTSTestResponse(
            enabled=True,
            language=req.language,
            voice_instruct=voice_instruct,
            input_text=req.text,
            normalized_text=normalized_text,
            synthesis_text=synthesis_text,
            content_type=content_type,
            audio_bytes=len(audio_bytes),
            audio_base64=base64.b64encode(audio_bytes).decode("ascii"),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc


@app.post("/vision/test", response_model=VisionTestResponse)
def vision_test(req: VisionTestRequest) -> VisionTestResponse:
    try:
        return VisionTestResponse(**answer_vision(req.prompt, req.image_data_url))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc

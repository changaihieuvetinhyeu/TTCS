import base64
import logging
import re
from typing import Any

import httpx

from app.chat_policy import (
    build_high_risk_response,
    build_insufficient_context_response,
    build_red_flag_response,
    detect_high_risk_request,
    detect_red_flags,
)
from app.config import settings
from app.context_builder import build_sources, format_sources_for_prompt
from app.graphrag_proxy import graphrag_chat
from app.retrieve_graph_augmented import retrieve_graph_augmented
from app.tts_service import clean_tts_text, synthesize_tts

chat_logger = logging.getLogger("clinic.chat")
MAX_ANSWER_CHARS = 650
MAX_SPOKEN_ANSWER_CHARS = 360
MAX_SPOKEN_SENTENCES = 3
THINK_LEAK_PATTERNS = [
    r"<think>.*?</think>",
    r"Thinking Process:",
    r"\bReasoning:\b",
    r"\bChain of Thought\b",
]
TTS_META_LEAK_PATTERNS = (
    r"\[(S\d+)\]",
    r"<[^>]+>",
    r"`{1,3}",
    r"\*{1,3}",
    r"_{1,3}",
)


def strip_think_blocks(text: str) -> str:
    if not text:
        return text

    # Xóa block <think>...</think>
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)

    # Xóa trường hợp model in "Thinking Process:" rồi tới </think>
    text = re.sub(
        r"Thinking Process:.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE
    )

    # Fallback: nếu vẫn còn "Thinking Process:" thì chỉ giữ phần trả lời cuối
    if "Thinking Process:" in text:
        if "</think>" in text:
            text = text.split("</think>")[-1]
        else:
            parts = re.split(r"\n\s*\n", text.strip())
            text = parts[-1] if parts else text

    text = re.sub(r"^\s*</think>\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def extract_final_content(data: dict) -> str:
    choices = data.get("choices") or []
    if not choices:
        return ""

    message = choices[0].get("message") or {}

    content = message.get("content")

    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(p for p in parts if p).strip()

    # reasoning parser có thể trả reasoning riêng; content có thể rỗng/None
    reasoning = message.get("reasoning") or message.get("reasoning_content") or ""

    if isinstance(reasoning, str) and reasoning.strip():
        return ""

    return ""


def extract_cited_source_ids(text: str) -> list[str]:
    return sorted(set(re.findall(r"\[(S\d+)\]", text)))


def detect_answer_quality_issues(answer: str) -> list[str]:
    issues: list[str] = []
    trimmed = answer.strip()

    if not trimmed:
        return ["empty_answer"]

    if len(trimmed) > MAX_ANSWER_CHARS:
        issues.append("answer_too_long")

    if not extract_cited_source_ids(trimmed):
        issues.append("missing_citation")

    for pattern in THINK_LEAK_PATTERNS:
        if re.search(pattern, trimmed, flags=re.DOTALL | re.IGNORECASE):
            issues.append("reasoning_leak")
            break

    return issues


def _clean_tts_script(text: str) -> str:
    cleaned = strip_think_blocks(text or "")
    cleaned = cleaned.strip(" '\"`")
    for pattern in TTS_META_LEAK_PATTERNS:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"[•▪◦●]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return clean_tts_text(cleaned)


def _truncate_at_word_boundary(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rsplit(" ", 1)[0] or text[:max_chars]
    return clipped.rstrip(" ,;:-") + "."


def limit_spoken_answer(
    text: str,
    max_chars: int = MAX_SPOKEN_ANSWER_CHARS,
    max_sentences: int = MAX_SPOKEN_SENTENCES,
) -> str:
    cleaned = _clean_tts_script(text)
    if len(cleaned) <= max_chars:
        return cleaned

    sentences = [
        item.strip()
        for item in re.findall(r"[^.!?\n]+[.!?]?", cleaned)
        if item.strip()
    ]
    kept: list[str] = []
    for sentence in sentences:
        if len(kept) >= max_sentences:
            break
        candidate = " ".join([*kept, sentence]).strip()
        if kept and len(candidate) > max_chars:
            break
        kept.append(sentence)

    shortened = " ".join(kept).strip() or cleaned
    shortened = _truncate_at_word_boundary(shortened, max_chars)
    if shortened and shortened[-1] not in ".!?":
        shortened += "."
    return shortened


async def normalize_text_for_tts(text: str, language: str = "vi") -> str:
    cleaned_input = _clean_tts_script(text)
    if not cleaned_input:
        return ""

    if not (settings.LLM_BASE_URL and settings.LLM_API_KEY and settings.LLM_MODEL):
        return cleaned_input

    body = {
        "model": settings.LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là bộ chuẩn hóa văn bản ẩn cho Text-to-Speech trong lĩnh vực y tế. "
                    "Hãy biến văn bản đầu vào thành kịch bản đọc tự nhiên, chính xác, dễ phát âm nhưng tuyệt đối không làm đổi nghĩa.\n"
                    "Quy tắc bắt buộc:\n"
                    "1. Giữ nguyên toàn bộ thông tin y khoa, mức độ, khuyến nghị và tên riêng quan trọng.\n"
                    "2. Xóa markdown, citation, ký hiệu trang trí, thẻ HTML, ký hiệu thừa.\n"
                    "3. Ưu tiên mạnh việc chuẩn hóa các cụm số liệu, đơn vị đo, ký hiệu toán học và ký hiệu y khoa sang dạng dễ đọc. Ví dụ: '5ml' thành 'năm mi li lít', '500mg' thành 'năm trăm mi li gam', '37.5°C' thành 'ba mươi bảy phẩy năm độ xê', '120/80 mmHg' thành 'một trăm hai mươi trên tám mươi mi li mét thủy ngân'.\n"
                    "4. Bung các viết tắt tiếng Việt hoặc y khoa phổ biến nếu ngữ cảnh rất rõ, ví dụ BN thành bệnh nhân, BS thành bác sĩ, HA thành huyết áp. Nếu không chắc, giữ nguyên.\n"
                    "5. Giữ nguyên thuật ngữ, tên thuốc, tên bệnh, tên xét nghiệm, thuật ngữ tiếng Anh hoặc tiếng nước ngoài ở dạng chuẩn; không phiên âm sang tiếng Việt.\n"
                    "6. Tuyệt đối không dịch ngôn ngữ. Nếu đầu vào là tiếng Anh thì giữ tiếng Anh. Nếu đầu vào là tiếng Việt thì giữ tiếng Việt. Nếu đầu vào trộn nhiều ngôn ngữ, phải giữ nguyên từng đoạn theo ngôn ngữ gốc của chúng.\n"
                    "7. Không được đổi 'Hello' thành 'Xin chào', không được đổi tiếng Anh sang tiếng Việt hay ngược lại, trừ khi chính văn bản gốc đã có cả hai dạng.\n"
                    "8. Với từ vựng thông thường không liên quan đến số liệu, đơn vị, ký hiệu hay viết tắt khó đọc, hãy giữ nguyên tối đa; không được tự ý diễn đạt lại chỉ để câu văn 'hay hơn'.\n"
                    "9. Chỉnh dấu câu để nhịp đọc tự nhiên hơn, nhưng không được thêm ý mới.\n"
                    "10. Chỉ trả về văn bản đã chuẩn hóa, không giải thích gì thêm."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Ngôn ngữ ưu tiên: {language or 'vi'}\n\n"
                    "Văn bản cần chuẩn hóa cho TTS:\n"
                    f"{cleaned_input}"
                ),
            },
        ],
        "temperature": 0.0,
        "max_tokens": 700,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            res = await client.post(
                f"{settings.LLM_BASE_URL}/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.LLM_API_KEY}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
        if res.status_code != 200:
            chat_logger.warning(
                "TTS normalizer failed with status %s: %s",
                res.status_code,
                res.text,
            )
            return cleaned_input

        normalized = extract_final_content(res.json())
        normalized = _clean_tts_script(normalized)
        return normalized or cleaned_input
    except Exception as exc:
        chat_logger.warning(
            "TTS normalization failed, falling back to cleaned text: %s",
            exc,
        )
        return cleaned_input


async def call_grounded_llm(
    question: str,
    source_block: str,
    repair_instructions: list[str] | None = None,
) -> tuple[str, dict]:
    system_prompt = (
        "Bạn là trợ lý thông tin cho phòng khám tư nhân.\n"
        "Quy tắc bắt buộc:\n"
        "1. Chỉ trả lời dựa trên các nguồn được cung cấp.\n"
        "2. Không tự thêm kiến thức ngoài nguồn.\n"
        "3. Không chẩn đoán, không kê đơn, không đưa liều dùng cụ thể.\n"
        "4. Nếu nguồn không đủ, phải nói rõ là chưa đủ thông tin.\n"
        "5. Mọi phát biểu thực tế phải có citation dạng [S1], [S2].\n"
        "6. Trả lời ngắn gọn, rõ ràng, bằng tiếng Việt.\n"
        "6a. Phù hợp để đọc bằng giọng nói: tối đa 2 đến 3 câu, khoảng 50 từ.\n"
        "7. Tuyệt đối không in phân tích, outline, reasoning, thinking process.\n"
        "8. Chỉ in câu trả lời cuối cùng cho người dùng.\n"
    )

    user_prompt = (
        f"Câu hỏi của người dùng:\n{question}\n\n"
        f"Nguồn tham chiếu:\n{source_block}\n\n"
        "Hãy trả lời bằng tiếng Việt, ngắn gọn, có citation nội dòng, tối đa khoảng 50 từ."
    )
    if repair_instructions:
        user_prompt += (
            "\n\nLần trả lời này phải sửa các lỗi sau: "
            + ", ".join(repair_instructions)
            + ". Không được in reasoning và phải giữ câu trả lời thật ngắn."
        )

    body = {
        "model": settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 120,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        res = await client.post(
            f"{settings.LLM_BASE_URL}/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.LLM_API_KEY}",
                "Content-Type": "application/json",
            },
            json=body,
        )

    if res.status_code != 200:
        raise RuntimeError(f"LLM chat failed: {res.status_code} {res.text}")

    data = res.json()
    answer = extract_final_content(data)
    answer = strip_think_blocks(answer)
    return answer, data


async def call_open_llm(question: str, language: str = "vi") -> tuple[str, dict]:
    system_prompt = (
        "Bạn là trợ lý VTuber hỗ trợ phòng khám A* Care Clinic. "
        "Trả lời trực tiếp bằng tiếng Việt, tự nhiên, phù hợp để đọc thành tiếng. "
        "Dùng kiến thức y khoa tổng quát và hướng dẫn hành chính phòng khám, nhưng không thay thế bác sĩ. "
        "Không chẩn đoán, không kê đơn, không nêu tên thuốc cụ thể, không đề xuất liều lượng. "
        "Nếu người dùng hỏi về điều trị hoặc thuốc, hãy khuyên họ trao đổi với bác sĩ và chuẩn bị thông tin về triệu chứng, bệnh nền, dị ứng, thuốc đang dùng. "
        "Nếu có dấu hiệu cấp cứu như khó thở, đau ngực dữ dội, yếu liệt, chảy máu không cầm, mất ý thức hoặc ý nghĩ tự làm hại bản thân, hãy khuyên đi cấp cứu ngay. "
        "Giữ câu trả lời 2 đến 3 câu ngắn, tối đa khoảng 50 từ, không markdown, không bullet, không citation, không nhắc graph hay hệ thống nội bộ."
    )
    body = {
        "model": settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    f"Ngôn ngữ ưu tiên: {language or 'vi'}\n\n"
                    f"Câu hỏi người dùng: {question}"
                ),
            },
        ],
        "temperature": 0.25,
        "max_tokens": 140,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        res = await client.post(
            f"{settings.LLM_BASE_URL}/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.LLM_API_KEY}",
                "Content-Type": "application/json",
            },
            json=body,
        )

    if res.status_code != 200:
        raise RuntimeError(f"LLM fallback failed: {res.status_code} {res.text}")

    data = res.json()
    answer = strip_think_blocks(extract_final_content(data))
    return answer, data


async def maybe_attach_tts(
    answer: str,
    language: str,
    tts_enabled: bool,
    tts_voice_instruct: str | None,
) -> dict[str, Any] | None:
    if not (tts_enabled and settings.ENABLE_TTS):
        return None

    try:
        spoken_answer = limit_spoken_answer(answer)
        normalized_text = await normalize_text_for_tts(spoken_answer, language)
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


async def answer_chat_via_graphrag(
    question: str,
    top_k: int,
    session_id: str | None,
    identity_id: str | None,
    language: str,
    tts_enabled: bool,
    tts_voice_instruct: str | None,
) -> dict[str, Any]:
    proxied: dict[str, Any] | None = None
    fallback_reason: str | None = None
    try:
        proxied = await graphrag_chat(
            question=question,
            top_k=top_k,
            session_id=session_id,
            identity_id=identity_id,
            language=language,
            tts_enabled=tts_enabled,
            tts_voice_instruct=tts_voice_instruct,
        )
        if (proxied.get("mode") or "") == "insufficient_context":
            fallback_reason = "graphrag_insufficient_context"
    except Exception as exc:
        chat_logger.warning("GraphRAG unavailable, using local LLM fallback: %s", exc)
        fallback_reason = "graphrag_unavailable"

    if fallback_reason:
        try:
            answer, _ = await call_open_llm(question, language=language)
        except Exception as exc:
            chat_logger.warning("Local LLM fallback failed: %s", exc)
            answer = (
                "Mình chưa kết nối được hệ thống trả lời tự động. Bạn có thể thử lại sau "
                "hoặc liên hệ trực tiếp phòng khám. Nếu có triệu chứng nặng hoặc dấu hiệu "
                "cấp cứu, hãy đến cơ sở y tế gần nhất ngay."
            )
        tts_payload = await maybe_attach_tts(
            answer=answer,
            language=language,
            tts_enabled=tts_enabled,
            tts_voice_instruct=tts_voice_instruct,
        )
        return {
            "mode": "local_llm_fallback",
            "answer": answer,
            "session_id": session_id,
            "identity_id": identity_id,
            "citations": [],
            "safety": {
                "red_flag": False,
                "matched_rules": [],
                "requires_handoff": fallback_reason == "graphrag_unavailable",
            },
            "retrieval_meta": {
                **((proxied or {}).get("retrieval_meta") or {}),
                "backend_proxy": "local-llm",
                "fallback_reason": fallback_reason,
            },
            "graph": {
                "graph_facts": (proxied or {}).get("graph_facts") or [],
            },
            "tts": tts_payload,
        }

    citations = []
    for idx, citation in enumerate(proxied.get("citations") or [], start=1):
        citations.append(
            {
                "source_id": f"S{idx}",
                "chunk_id": citation.get("chunk_id", idx),
                "title": citation.get("title", f"Source {idx}"),
                "section_title": citation.get("section_title"),
                "category": citation.get("category"),
                "content": citation.get("content", ""),
            }
        )

    proxied_tts = proxied.get("tts")
    if isinstance(proxied_tts, dict) and proxied_tts:
        tts_payload = proxied_tts
    else:
        tts_payload = await maybe_attach_tts(
            answer=proxied.get("answer", ""),
            language=language,
            tts_enabled=tts_enabled,
            tts_voice_instruct=tts_voice_instruct,
        )

    return {
        "mode": proxied.get("mode", "grounded_answer"),
        "answer": proxied.get("answer", ""),
        "session_id": proxied.get("session_id"),
        "identity_id": proxied.get("identity_id") or identity_id,
        "citations": citations,
        "safety": proxied.get("safety")
        or {
            "red_flag": False,
            "matched_rules": [],
            "requires_handoff": False,
        },
        "retrieval_meta": {
            **(proxied.get("retrieval_meta") or {}),
            "backend_proxy": "graphrag-api",
        },
        "graph": {
            "graph_facts": proxied.get("graph_facts") or [],
        },
        "tts": tts_payload,
    }


async def answer_chat(
    question: str,
    session_id: str | None = None,
    identity_id: str | None = None,
    top_k: int = 5,
    language: str = "vi",
    tts_enabled: bool = False,
    tts_voice_instruct: str | None = None,
) -> dict[str, Any]:
    red_flags = detect_red_flags(question)
    if red_flags:
        return build_red_flag_response(question, red_flags)

    high_risk = detect_high_risk_request(question)
    if high_risk:
        return build_high_risk_response()

    if settings.USE_GRAPHRAG_PROXY:
        return await answer_chat_via_graphrag(
            question=question,
            top_k=top_k,
            session_id=session_id,
            identity_id=identity_id,
            language=language,
            tts_enabled=tts_enabled,
            tts_voice_instruct=tts_voice_instruct,
        )

    try:
        retrieval = retrieve_graph_augmented(
            query=question,
            top_k=top_k,
            category=None,
            language=language,
        )
    except Exception as exc:
        chat_logger.exception(
            {
                "event": "retrieval_unavailable",
                "mode": "clinic_support_fallback",
                "question_preview": question[:120],
                "error": repr(exc),
            }
        )
        answer = (
            "Hiện tại mình chưa truy cập được kho tri thức nội bộ của phòng khám, "
            "nên mình không thể xác nhận thông tin y khoa cụ thể. Mình vẫn có thể "
            "hỗ trợ ghi nhận triệu chứng, gợi ý bạn chuẩn bị thông tin khi đi khám "
            "và hướng dẫn đặt lịch. Nếu triệu chứng đang nặng lên, kéo dài, hoặc bạn "
            "không chắc mức độ nguy hiểm, hãy liên hệ phòng khám hoặc bác sĩ để được "
            "đánh giá trực tiếp."
        )
        tts_payload = await maybe_attach_tts(
            answer=answer,
            language=language,
            tts_enabled=tts_enabled,
            tts_voice_instruct=tts_voice_instruct,
        )
        return {
            "mode": "clinic_support_fallback",
            "answer": answer,
            "citations": [],
            "safety": {
                "red_flag": False,
                "matched_rules": [],
                "requires_handoff": True,
            },
            "retrieval_meta": {
                "strategy": "retrieval_unavailable",
                "error": repr(exc),
                "kb_unavailable": True,
            },
            "graph": None,
            "tts": tts_payload,
        }

    results = retrieval.get("results", [])
    if not results:
        payload = build_insufficient_context_response()
        payload["retrieval_meta"] = retrieval.get("retrieval_meta", {})
        return payload

    sources = build_sources(results, max_sources=4, max_chars=500)
    source_block = format_sources_for_prompt(sources)

    thinking_requested = False

    answer, _ = await call_grounded_llm(
        question=question,
        source_block=source_block,
    )

    thinking_fallback = False
    answer_quality_issues = detect_answer_quality_issues(answer)

    # Retry non-thinking nếu output rỗng, thiếu citation, lộ reasoning hoặc quá dài.
    if answer_quality_issues and (
        any(
            issue
            in {"missing_citation", "reasoning_leak", "answer_too_long", "empty_answer"}
            for issue in answer_quality_issues
        )
    ):
        answer, _ = await call_grounded_llm(
            question=question,
            source_block=source_block,
            repair_instructions=answer_quality_issues,
        )
        answer_quality_issues = detect_answer_quality_issues(answer)

    if not answer.strip():
        payload = build_insufficient_context_response()
        payload["retrieval_meta"] = {
            **retrieval.get("retrieval_meta", {}),
            "thinking_requested": thinking_requested,
            "thinking_enabled": False,
            "thinking_fallback": thinking_fallback,
            "answer_quality_issues": answer_quality_issues,
        }
        return payload

    cited_ids = extract_cited_source_ids(answer)
    cited_sources = [s for s in sources if s["source_id"] in cited_ids]

    if not cited_sources:
        answer = f"{answer} [S1]"
        cited_sources = [sources[0]]

    chat_logger.info(
        {
            "event": "chat_completed",
            "mode": "grounded_answer",
            "question_preview": question[:120],
            "strategy": retrieval.get("retrieval_meta", {}).get("strategy"),
            "has_graph": retrieval.get("graph") is not None,
            "citation_count": len(cited_sources),
            "thinking_requested": thinking_requested,
            "thinking_enabled": False,
            "thinking_fallback": thinking_fallback,
            "answer_quality_issues": answer_quality_issues,
        }
    )

    tts_payload = await maybe_attach_tts(
        answer=answer,
        language=language,
        tts_enabled=tts_enabled,
        tts_voice_instruct=tts_voice_instruct,
    )

    return {
        "mode": "grounded_answer",
        "answer": answer,
        "citations": cited_sources,
        "safety": {
            "red_flag": False,
            "matched_rules": [],
            "requires_handoff": False,
        },
        "retrieval_meta": {
            **retrieval.get("retrieval_meta", {}),
            "thinking_requested": thinking_requested,
            "thinking_enabled": False,
            "thinking_fallback": thinking_fallback,
            "answer_quality_issues": answer_quality_issues,
        },
        "graph": retrieval.get("graph"),
        "tts": tts_payload,
    }

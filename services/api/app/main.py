import base64
import time
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.asr_service import fetch_asr_remote_config, transcribe_asr
from app.avatar_timeline import timeline_from_audio_bytes
from app.chat_service import (
    answer_chat,
    extract_final_content,
    limit_spoken_answer,
    normalize_text_for_tts,
    strip_think_blocks,
)
from app.config import settings
from app.graph_lookup import get_neighbors, search_entities
from app.graphrag_proxy import graphrag_clear_chat_history, graphrag_retrieve
from app.health import router as health_router
from app.middleware import RequestContextMiddleware
from app.retrieve_graph_augmented import retrieve_graph_augmented
from app.security import ApiSecurityMiddleware
from app.schemas import (
    ChatRequest,
    ASRConfigResponse,
    ASRTranscribeResponse,
    ChatHistoryClearResponse,
    LLMTestRequest,
    RetrieveRequest,
    TTSSynthesizeRequest,
    TTSTestResponse,
    VTuberAssistantRequest,
    VTuberAssistantResponse,
    VTuberSpeakRequest,
    VTuberSpeakResponse,
    VisionTestRequest,
)
from app.tts_service import clean_tts_text, get_tts_config, synthesize_tts
from app.vision_service import answer_vision

app = FastAPI(title="Clinic Chatbot API")
app.add_middleware(RequestContextMiddleware)
app.add_middleware(ApiSecurityMiddleware)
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
app.include_router(health_router)


MEDICAL_DISCLAIMER = (
    "Lưu ý: Trợ lý này chỉ hỗ trợ thông tin và hướng dẫn hành chính cho phòng khám, "
    "không thay thế bác sĩ, không chẩn đoán và không kê đơn."
)
EMERGENCY_NOTICE = (
    "Nếu bạn có dấu hiệu cấp cứu như khó thở, đau ngực dữ dội, yếu/liệt một bên, "
    "chảy máu không cầm, mất ý thức hoặc ý nghĩ tự làm hại bản thân, hãy gọi cấp cứu "
    "hoặc đến cơ sở y tế gần nhất ngay lập tức."
)
CLINIC_INFO = {
    "name": "A Star Care Clinic",
    "role": "Virtual clinic receptionist and medical support assistant",
    "appointment_hint": (
        "Bạn có thể hỏi về đặt lịch, chuẩn bị trước khi khám hoặc thông tin dịch vụ. "
        "Với triệu chứng mới hoặc nặng, trợ lý sẽ khuyến nghị gặp bác sĩ."
    ),
    "safety_scope": [
        "Không chẩn đoán.",
        "Không kê đơn hoặc đưa liều thuốc.",
        "Khuyến nghị đi khám khi có triệu chứng đáng lo.",
        "Hướng dẫn cấp cứu ngay khi phát hiện dấu hiệu nguy hiểm.",
    ],
}


def _ensure_medical_disclaimer(answer: str) -> str:
    clean_answer = (answer or "").strip()
    if not clean_answer:
        clean_answer = (
            "Mình chưa có đủ thông tin để hỗ trợ chắc chắn. Bạn nên liên hệ phòng khám "
            "hoặc bác sĩ để được hướng dẫn phù hợp."
        )

    lowered = clean_answer.lower()
    if "không thay thế bác sĩ" in lowered and "không chẩn đoán" in lowered:
        return clean_answer

    return f"{clean_answer}\n\n{MEDICAL_DISCLAIMER}"


def _emergency_notice_for_safety(safety: dict[str, Any] | None) -> str | None:
    safety = safety or {}
    if safety.get("red_flag") or safety.get("requires_handoff"):
        return EMERGENCY_NOTICE
    return None


@app.get("/graph/entities")
async def graph_entities(q: str, limit: int = 10):
    return {
        "query": q,
        "results": search_entities(q, limit),
    }


@app.get("/health/components")
async def health_components():
    return {
        "embed_model_loaded": True,
        "reranker_enabled": settings.ENABLE_RERANK,
        "tts_enabled": settings.ENABLE_TTS,
        "asr_enabled": settings.ENABLE_ASR,
        "graphrag_proxy_enabled": settings.USE_GRAPHRAG_PROXY,
    }


@app.post("/internal/warmup-embed")
async def warmup_embed():
    from app.retrieve_common import warmup_embed_model

    warmup_embed_model()
    return {"status": "ok"}


@app.post("/internal/warmup-reranker")
async def warmup_reranker():
    from app.reranker import get_reranker

    get_reranker()
    return {"status": "ok"}


@app.get("/graph/neighbors")
async def graph_neighbors(name: str, limit: int = 20):
    return {
        "entity": name,
        "results": get_neighbors(name, limit),
    }


@app.post("/llm-test")
async def llm_test(payload: LLMTestRequest) -> dict[str, Any]:
    body = {
        "model": settings.LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý thử nghiệm cho phòng khám. "
                    "Trả lời ngắn gọn, rõ ràng, bằng tiếng Việt. /no_think"
                ),
            },
            {"role": "user", "content": payload.question},
        ],
        "temperature": 0.2,
    }

    try:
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
            raise HTTPException(status_code=502, detail=res.text)

        data = res.json()
        answer = extract_final_content(data)
        answer = strip_think_blocks(answer)

        return {"model": settings.LLM_MODEL, "answer": answer}

    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.delete("/chat/history", response_model=ChatHistoryClearResponse)
async def clear_chat_history_endpoint(
    session_id: str,
    purge_memory: bool = True,
):
    try:
        if not settings.USE_GRAPHRAG_PROXY:
            return ChatHistoryClearResponse(
                ok=True,
                session_id=session_id,
                cleared=False,
                memory_purged=False,
            )
        return ChatHistoryClearResponse(
            **(
                await graphrag_clear_chat_history(
                    session_id=session_id,
                    purge_memory=purge_memory,
                )
            )
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/retrieve")
async def retrieve_endpoint(payload: RetrieveRequest):
    try:
        if settings.USE_GRAPHRAG_PROXY:
            return await graphrag_retrieve(
                query=payload.query,
                top_k=payload.top_k,
                session_id=payload.session_id,
                identity_id=payload.identity_id,
            )
        return retrieve_graph_augmented(
            query=payload.query,
            top_k=payload.top_k,
            category=payload.category,
            language=payload.language,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/chat")
async def chat_endpoint(payload: ChatRequest):
    try:
        return await answer_chat(
            question=payload.question,
            session_id=payload.session_id,
            identity_id=payload.identity_id,
            top_k=payload.top_k,
            language=payload.language or "vi",
            tts_enabled=payload.tts_enabled,
            tts_voice_instruct=payload.tts_voice_instruct,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/vtuber/medical-assistant", response_model=VTuberAssistantResponse)
async def vtuber_medical_assistant_endpoint(
    payload: VTuberAssistantRequest,
) -> VTuberAssistantResponse:
    try:
        started = time.perf_counter()
        chat_payload = await answer_chat(
            question=payload.question,
            session_id=payload.session_id,
            identity_id=payload.identity_id,
            top_k=payload.top_k,
            language=payload.language or "vi",
            tts_enabled=False,
            tts_voice_instruct=None,
        )

        raw_answer = chat_payload.get("answer", "")
        safe_answer = _ensure_medical_disclaimer(raw_answer)
        spoken_answer = limit_spoken_answer(raw_answer) or limit_spoken_answer(safe_answer)
        safety = chat_payload.get("safety") or {}
        emergency_notice = _emergency_notice_for_safety(safety)
        tts_payload: dict[str, Any] | None = None
        avatar_timeline: dict[str, Any] | None = None

        if payload.tts_enabled:
            if settings.ENABLE_TTS:
                try:
                    voice_instruct = (
                        payload.tts_voice_instruct
                        or get_tts_config()["default_voice_instruct"]
                    )
                    normalized_text = await normalize_text_for_tts(
                        spoken_answer,
                        payload.language or "vi",
                    )
                    audio_bytes, content_type = await synthesize_tts(
                        text=normalized_text,
                        voice_instruct=voice_instruct,
                        language=payload.language or "vi",
                    )
                    avatar_timeline = timeline_from_audio_bytes(
                        audio_bytes,
                        content_type=content_type,
                        text=normalized_text,
                    )
                    tts_payload = {
                        "enabled": True,
                        "content_type": content_type,
                        "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                        "voice_instruct": voice_instruct,
                        "normalized_text": normalized_text,
                    }
                except Exception as exc:
                    tts_payload = {
                        "enabled": False,
                        "error": str(exc),
                    }
                    avatar_timeline = timeline_from_audio_bytes(
                        b"",
                        text=spoken_answer,
                    )
            else:
                tts_payload = {
                    "enabled": False,
                    "error": "TTS extension is disabled",
                }
                avatar_timeline = timeline_from_audio_bytes(b"", text=spoken_answer)

        retrieval_meta = {
            **(chat_payload.get("retrieval_meta") or {}),
            "vtuber_assistant": True,
            "spoken_answer_chars": len(spoken_answer),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }

        return VTuberAssistantResponse(
            mode=chat_payload.get("mode", "clinic_support"),
            answer=safe_answer,
            session_id=chat_payload.get("session_id") or payload.session_id,
            identity_id=chat_payload.get("identity_id") or payload.identity_id,
            citations=chat_payload.get("citations") or [],
            safety=safety,
            retrieval_meta=retrieval_meta,
            graph=chat_payload.get("graph"),
            tts=tts_payload,
            avatar_timeline=avatar_timeline,
            disclaimer=MEDICAL_DISCLAIMER,
            emergency_notice=emergency_notice,
            clinic_info=CLINIC_INFO,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/vtuber/speak", response_model=VTuberSpeakResponse)
async def vtuber_speak_endpoint(payload: VTuberSpeakRequest) -> VTuberSpeakResponse:
    if not settings.ENABLE_TTS:
        raise HTTPException(status_code=404, detail="TTS extension is disabled")

    try:
        started = time.perf_counter()
        voice_instruct = (payload.tts_voice_instruct or "").strip() or get_tts_config()[
            "default_voice_instruct"
        ]
        normalized_text = await normalize_text_for_tts(
            payload.text,
            payload.language or "vi",
        )
        audio_bytes, content_type = await synthesize_tts(
            text=normalized_text,
            voice_instruct=voice_instruct,
            language=payload.language or "vi",
        )
        avatar_timeline = timeline_from_audio_bytes(
            audio_bytes,
            content_type=content_type,
            text=normalized_text,
        )
        return VTuberSpeakResponse(
            input_text=payload.text,
            normalized_text=normalized_text,
            tts={
                "enabled": True,
                "content_type": content_type,
                "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                "voice_instruct": voice_instruct,
                "normalized_text": normalized_text,
            },
            avatar_timeline=avatar_timeline,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/vision/test")
async def vision_test_endpoint(payload: VisionTestRequest):
    try:
        return await answer_vision(
            prompt=payload.prompt,
            image_data_url=payload.image_data_url,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.get("/tts/config")
async def tts_config_endpoint():
    return get_tts_config()


@app.get("/asr/config", response_model=ASRConfigResponse)
async def asr_config_endpoint() -> ASRConfigResponse:
    if not settings.ENABLE_ASR:
        return ASRConfigResponse(
            enabled=False,
            language="vi",
            supports_recording_upload=False,
        )

    try:
        payload = await fetch_asr_remote_config()
        return ASRConfigResponse(**payload)
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/asr/transcribe", response_model=ASRTranscribeResponse)
async def asr_transcribe_endpoint(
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
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/tts/synthesize")
async def tts_synthesize_endpoint(payload: TTSSynthesizeRequest):
    if not settings.ENABLE_TTS:
        raise HTTPException(status_code=404, detail="TTS extension is disabled")

    try:
        normalized_text = await normalize_text_for_tts(payload.text, payload.language)
        audio_bytes, content_type = await synthesize_tts(
            text=normalized_text,
            voice_instruct=payload.voice_instruct,
            language=payload.language,
        )
        return Response(content=audio_bytes, media_type=content_type)
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e


@app.post("/tts/test", response_model=TTSTestResponse)
async def tts_test_endpoint(payload: TTSSynthesizeRequest) -> TTSTestResponse:
    if not settings.ENABLE_TTS:
        raise HTTPException(status_code=404, detail="TTS extension is disabled")

    try:
        started = time.perf_counter()
        input_text = payload.text
        normalized_text = await normalize_text_for_tts(input_text, payload.language)
        synthesis_text = clean_tts_text(normalized_text)
        voice_instruct = (payload.voice_instruct or "").strip() or get_tts_config()[
            "default_voice_instruct"
        ]
        audio_bytes, content_type = await synthesize_tts(
            text=normalized_text,
            voice_instruct=voice_instruct,
            language=payload.language,
        )
        return TTSTestResponse(
            enabled=True,
            language=payload.language,
            voice_instruct=voice_instruct,
            input_text=input_text,
            normalized_text=normalized_text,
            synthesis_text=synthesis_text,
            content_type=content_type,
            audio_bytes=len(audio_bytes),
            audio_base64=base64.b64encode(audio_bytes).decode("ascii"),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=repr(e)) from e

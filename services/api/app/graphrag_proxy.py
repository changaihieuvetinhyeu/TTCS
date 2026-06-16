from __future__ import annotations

import httpx

from app.config import settings


async def graphrag_retrieve(
    query: str,
    top_k: int,
    *,
    session_id: str | None = None,
    identity_id: str | None = None,
    query_domain: str | None = None,
) -> dict:
    async with httpx.AsyncClient(timeout=180.0) as client:
        response = await client.post(
            f"{settings.GRAPHRAG_API_BASE_URL}/retrieve",
            json={
                "query": query,
                "top_k": top_k,
                "session_id": session_id,
                "identity_id": identity_id,
                "query_domain": query_domain,
            },
        )

    if response.status_code != 200:
        raise RuntimeError(
            f"GraphRAG retrieve failed: {response.status_code} {response.text}"
        )

    return response.json()


async def graphrag_chat(
    question: str,
    top_k: int,
    *,
    session_id: str | None = None,
    identity_id: str | None = None,
    language: str = "vi",
    tts_enabled: bool = False,
    tts_voice_instruct: str | None = None,
) -> dict:
    async with httpx.AsyncClient(timeout=240.0) as client:
        response = await client.post(
            f"{settings.GRAPHRAG_API_BASE_URL}/chat",
            json={
                "question": question,
                "session_id": session_id,
                "identity_id": identity_id,
                "top_k": top_k,
                "language": language,
                "tts_enabled": tts_enabled,
                "tts_voice_instruct": tts_voice_instruct,
            },
        )

    if response.status_code != 200:
        raise RuntimeError(
            f"GraphRAG chat failed: {response.status_code} {response.text}"
        )

    return response.json()


async def graphrag_clear_chat_history(
    session_id: str,
    *,
    purge_memory: bool = True,
) -> dict:
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.delete(
            f"{settings.GRAPHRAG_API_BASE_URL}/chat/history",
            params={
                "session_id": session_id,
                "purge_memory": str(purge_memory).lower(),
            },
        )

    if response.status_code != 200:
        raise RuntimeError(
            f"GraphRAG clear chat history failed: {response.status_code} {response.text}"
        )

    return response.json()

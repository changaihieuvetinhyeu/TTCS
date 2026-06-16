from __future__ import annotations

from typing import Any

import httpx

from app.config import settings

ASR_LANGUAGE = "vi"


def get_asr_config() -> dict[str, Any]:
    return {
        "enabled": settings.ENABLE_ASR,
        "language": ASR_LANGUAGE,
        "supports_recording_upload": True,
    }


async def fetch_asr_remote_config() -> dict[str, Any]:
    if not settings.ENABLE_ASR:
        return get_asr_config()

    async with httpx.AsyncClient(timeout=settings.ASR_TIMEOUT_SEC) as client:
        response = await client.get(f"{settings.ASR_BASE_URL}/config")

    if response.status_code != 200:
        raise RuntimeError(
            f"ASR service failed: {response.status_code} {response.text}"
        )

    payload = response.json()
    payload.setdefault("enabled", True)
    payload.setdefault("language", ASR_LANGUAGE)
    return payload


async def transcribe_asr(
    *,
    filename: str,
    content_type: str,
    audio_bytes: bytes,
    language: str = ASR_LANGUAGE,
) -> dict[str, Any]:
    if not settings.ENABLE_ASR:
        raise RuntimeError("ASR extension is disabled")

    files = {
        "file": (filename, audio_bytes, content_type),
    }
    data = {"language": language or ASR_LANGUAGE}

    async with httpx.AsyncClient(timeout=settings.ASR_TIMEOUT_SEC) as client:
        response = await client.post(
            f"{settings.ASR_BASE_URL}/transcribe",
            data=data,
            files=files,
        )

    if response.status_code != 200:
        raise RuntimeError(
            f"ASR service failed: {response.status_code} {response.text}"
        )

    return response.json()

from __future__ import annotations

from app.config import settings
from app.llm_client import LLMClient


def answer_vision(prompt: str, image_data_url: str) -> dict[str, str]:
    if not image_data_url.startswith("data:image/") or ";base64," not in image_data_url:
        raise ValueError("image_data_url must be a base64 data URL for an image")

    client = LLMClient(settings.LLM_BASE_URL, settings.LLM_API_KEY, settings.LLM_MODEL)
    if not client.enabled:
        raise RuntimeError("LLM client is not configured")

    answer = client.answer_vision(prompt=prompt, image_data_url=image_data_url)
    return {
        "model": settings.LLM_MODEL or "",
        "answer": answer,
    }

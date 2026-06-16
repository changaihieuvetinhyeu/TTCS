from __future__ import annotations

import httpx

from app.chat_service import extract_final_content, strip_think_blocks
from app.config import settings


def _validate_image_data_url(image_data_url: str) -> None:
    if not image_data_url.startswith("data:image/"):
        raise ValueError("image_data_url must be a data URL for an image")

    if ";base64," not in image_data_url:
        raise ValueError("image_data_url must be base64-encoded")


async def answer_vision(prompt: str, image_data_url: str) -> dict[str, str]:
    _validate_image_data_url(image_data_url)

    body = {
        "model": settings.LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý thị giác thử nghiệm cho phòng khám. "
                    "Hãy mô tả và phân tích ảnh bằng tiếng Việt, ngắn gọn, trực tiếp. "
                    "Không in reasoning, không in thinking process. /no_think"
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            },
        ],
        "temperature": 0.2,
        "max_tokens": 300,
        "chat_template_kwargs": {
            "enable_thinking": False,
        },
    }

    async with httpx.AsyncClient(timeout=180.0) as client:
        res = await client.post(
            f"{settings.LLM_BASE_URL}/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.LLM_API_KEY}",
                "Content-Type": "application/json",
            },
            json=body,
        )

    if res.status_code != 200:
        raise RuntimeError(f"Vision chat failed: {res.status_code} {res.text}")

    data = res.json()
    answer = strip_think_blocks(extract_final_content(data))

    if not answer:
        raise RuntimeError("Vision chat returned an empty answer")

    return {
        "model": settings.LLM_MODEL,
        "answer": answer,
    }

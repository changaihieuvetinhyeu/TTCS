from __future__ import annotations

import re
from typing import Any

import httpx

from app.config import settings

TTS_LANGUAGE = "vi"
DEFAULT_VOICE_INSTRUCT = "female, young adult, moderate pitch"
VOICE_OPTIONS = {
    "gender": [
        {"value": "female", "label": "Nữ"},
        {"value": "male", "label": "Nam"},
    ],
    "age": [
        {"value": "young adult", "label": "Trẻ"},
        {"value": "middle-aged", "label": "Trung niên"},
        {"value": "elderly", "label": "Lớn tuổi"},
    ],
    "pitch": [
        {"value": "low pitch", "label": "Trầm"},
        {"value": "moderate pitch", "label": "Vừa"},
        {"value": "high pitch", "label": "Cao"},
    ],
    "style": [
        {"value": "", "label": "Bình thường"},
        {"value": "whisper", "label": "Thì thầm"},
    ],
}

_DIGITS_VI = [
    "không",
    "một",
    "hai",
    "ba",
    "bốn",
    "năm",
    "sáu",
    "bảy",
    "tám",
    "chín",
]

_UNIT_PATTERNS = [
    ("mmhg", "mi li mét thủy ngân"),
    ("mg/dl", "mi li gam trên đề xi lít"),
    ("mmol/l", "mi li mol trên lít"),
    ("mcg", "mi crô gam"),
    ("µg", "mi crô gam"),
    ("kg", "ki lô gam"),
    ("mg", "mi li gam"),
    ("ml", "mi li lít"),
    ("km", "ki lô mét"),
    ("cm", "xen ti mét"),
    ("mm", "mi li mét"),
    ("°c", "độ xê"),
    ("bpm", "nhịp trên phút"),
    ("l", "lít"),
    ("g", "gam"),
    ("m", "mét"),
    ("%", "phần trăm"),
]


def _read_two_digits_vi(value: int) -> str:
    if value < 10:
        return _DIGITS_VI[value]
    if value < 20:
        if value == 10:
            return "mười"
        if value == 15:
            return "mười lăm"
        return f"mười {_DIGITS_VI[value % 10]}"

    tens = value // 10
    ones = value % 10
    base = f"{_DIGITS_VI[tens]} mươi"
    if ones == 0:
        return base
    if ones == 1:
        return f"{base} mốt"
    if ones == 4:
        return f"{base} bốn"
    if ones == 5:
        return f"{base} lăm"
    return f"{base} {_DIGITS_VI[ones]}"


def _read_three_digits_vi(value: int, *, force_hundreds: bool = False) -> str:
    hundreds = value // 100
    remainder = value % 100
    parts: list[str] = []

    if hundreds > 0:
        parts.append(f"{_DIGITS_VI[hundreds]} trăm")
    elif force_hundreds and remainder > 0:
        parts.append("không trăm")

    if remainder == 0:
        return " ".join(parts).strip()

    if remainder < 10 and (hundreds > 0 or force_hundreds):
        parts.append(f"lẻ {_DIGITS_VI[remainder]}")
        return " ".join(parts).strip()

    parts.append(_read_two_digits_vi(remainder))
    return " ".join(parts).strip()


def _number_to_vietnamese(value: int) -> str:
    if value == 0:
        return _DIGITS_VI[0]
    if value < 0:
        return f"âm {_number_to_vietnamese(abs(value))}"

    groups = [
        (1_000_000_000, "tỷ"),
        (1_000_000, "triệu"),
        (1_000, "nghìn"),
    ]
    remainder = value
    parts: list[str] = []

    for divisor, label in groups:
        chunk = remainder // divisor
        if chunk > 0:
            parts.append(_read_three_digits_vi(chunk))
            parts.append(label)
            remainder %= divisor

    if remainder > 0:
        force_hundreds = bool(parts) and remainder < 100
        parts.append(_read_three_digits_vi(remainder, force_hundreds=force_hundreds))

    return " ".join(part for part in parts if part).strip()


def _numeric_string_to_vietnamese(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return raw

    sign = ""
    if raw.startswith("-"):
        sign = "âm "
        raw = raw[1:]

    if raw.count(",") == 1 and raw.count(".") == 0:
        left, right = raw.split(",", 1)
        if len(right) == 3 and left.isdigit() and right.isdigit():
            raw = f"{left}{right}"
        elif left.isdigit() and right.isdigit():
            integer_part = _number_to_vietnamese(int(left))
            decimal_part = " ".join(_DIGITS_VI[int(ch)] for ch in right)
            return f"{sign}{integer_part} phẩy {decimal_part}".strip()

    if raw.count(".") == 1 and raw.count(",") == 0:
        left, right = raw.split(".", 1)
        if len(right) == 3 and left.isdigit() and right.isdigit():
            raw = f"{left}{right}"
        elif left.isdigit() and right.isdigit():
            integer_part = _number_to_vietnamese(int(left))
            decimal_part = " ".join(_DIGITS_VI[int(ch)] for ch in right)
            return f"{sign}{integer_part} phẩy {decimal_part}".strip()

    normalized = raw.replace(",", "").replace(".", "")
    if normalized.isdigit():
        return f"{sign}{_number_to_vietnamese(int(normalized))}".strip()

    return f"{sign}{raw}".strip()


def _expand_measurement_tokens(text: str) -> str:
    if not text:
        return text

    expanded = text
    for unit, spoken in _UNIT_PATTERNS:
        boundary = "" if unit == "%" else r"\b"
        ratio_pattern = re.compile(
            rf"(?<![\w/])(\d+(?:[.,]\d+)?)/(\d+(?:[.,]\d+)?)(\s*){re.escape(unit)}{boundary}",
            flags=re.IGNORECASE,
        )
        expanded = ratio_pattern.sub(
            lambda match: (
                f"{_numeric_string_to_vietnamese(match.group(1))} trên "
                f"{_numeric_string_to_vietnamese(match.group(2))} {spoken}"
            ),
            expanded,
        )

        boundary = "" if unit == "%" else r"\b"
        pattern = re.compile(
            rf"(?<![\w/])(\d+(?:[.,]\d+)?)(\s*){re.escape(unit)}{boundary}",
            flags=re.IGNORECASE,
        )
        expanded = pattern.sub(
            lambda match: f"{_numeric_string_to_vietnamese(match.group(1))} {spoken}",
            expanded,
        )
    return expanded


def get_tts_config() -> dict[str, Any]:
    return {
        "enabled": settings.ENABLE_TTS,
        "language": TTS_LANGUAGE,
        "default_voice_instruct": DEFAULT_VOICE_INSTRUCT,
        "voice_options": VOICE_OPTIONS,
    }


def clean_tts_text(text: str) -> str:
    text = re.sub(r"\[(S\d+)\]", "", text)
    text = _expand_measurement_tokens(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


async def synthesize_tts(
    text: str, voice_instruct: str | None, language: str = "vi"
) -> tuple[bytes, str]:
    if not settings.ENABLE_TTS:
        raise RuntimeError("TTS extension is disabled")

    if (language or TTS_LANGUAGE).lower() != TTS_LANGUAGE:
        raise RuntimeError("Only Vietnamese TTS is enabled in this deployment")

    cleaned_text = clean_tts_text(text)
    if not cleaned_text:
        raise RuntimeError("No usable text to synthesize")

    payload = {
        "text": cleaned_text,
        "voice_instruct": (voice_instruct or DEFAULT_VOICE_INSTRUCT).strip(),
        "language": TTS_LANGUAGE,
    }

    async with httpx.AsyncClient(timeout=settings.TTS_TIMEOUT_SEC) as client:
        response = await client.post(
            f"{settings.TTS_BASE_URL}/synthesize",
            json=payload,
        )

    if response.status_code != 200:
        raise RuntimeError(
            f"TTS service failed: {response.status_code} {response.text}"
        )

    return response.content, response.headers.get("content-type", "audio/wav")

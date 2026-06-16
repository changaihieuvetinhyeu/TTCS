from __future__ import annotations

import gc
import random
import re
from io import BytesIO
from threading import Lock

import numpy as np
import soundfile as sf
import torch
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from app.config import settings

try:
    from omnivoice import OmniVoice
except Exception as exc:  # pragma: no cover
    OmniVoice = None
    OMNIVOICE_IMPORT_ERROR = exc
else:
    OMNIVOICE_IMPORT_ERROR = None


app = FastAPI(title="Clinic OmniVoice TTS")

_models: dict[str, OmniVoice] = {}
_model_lock = Lock()


class SynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=12000)
    voice_instruct: str | None = Field(default=None, max_length=200)
    language: str = Field(default="vi", min_length=2, max_length=10)


def _resolve_dtype():
    value = settings.OMNIVOICE_DTYPE.lower()
    if value in {"float16", "fp16"}:
        return torch.float16
    if value in {"bfloat16", "bf16"}:
        return torch.bfloat16
    return torch.float32


def get_model(device_map: str | None = None):
    if OMNIVOICE_IMPORT_ERROR is not None:
        raise RuntimeError(f"Failed to import OmniVoice: {OMNIVOICE_IMPORT_ERROR!r}")

    resolved_device_map = device_map or settings.OMNIVOICE_DEVICE_MAP

    if resolved_device_map not in _models:
        with _model_lock:
            if resolved_device_map not in _models:
                _models[resolved_device_map] = OmniVoice.from_pretrained(
                    settings.OMNIVOICE_MODEL_ID,
                    device_map=resolved_device_map,
                    dtype=_resolve_dtype(),
                )
    return _models[resolved_device_map]


def _split_text(text: str, max_chars: int) -> list[str]:
    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []

    if len(normalized) <= max_chars:
        return [normalized]

    sentences = re.split(r"(?<=[\.\!\?;:])\s+", normalized)
    chunks: list[str] = []
    current = ""

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue

        if len(sentence) > max_chars:
            words = sentence.split()
            partial = ""
            for word in words:
                candidate = f"{partial} {word}".strip()
                if partial and len(candidate) > max_chars:
                    chunks.append(partial)
                    partial = word
                else:
                    partial = candidate
            if partial:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(partial)
            continue

        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > max_chars:
            chunks.append(current)
            current = sentence
        else:
            current = candidate

    if current:
        chunks.append(current)

    return chunks


def _to_numpy_audio(audio) -> np.ndarray:
    if isinstance(audio, np.ndarray):
        return audio.astype(np.float32, copy=False)

    if torch.is_tensor(audio):
        return audio.detach().float().cpu().numpy()

    return np.asarray(audio, dtype=np.float32)


def _concat_audio(
    chunks: list[np.ndarray], sample_rate: int, pause_ms: int
) -> np.ndarray:
    if not chunks:
        return np.zeros((1,), dtype=np.float32)

    pause_samples = max(0, int(sample_rate * pause_ms / 1000))
    silence = np.zeros((pause_samples,), dtype=np.float32)

    merged: list[np.ndarray] = []
    for index, chunk in enumerate(chunks):
        merged.append(chunk)
        if pause_samples and index < len(chunks) - 1:
            merged.append(silence)

    return np.concatenate(merged, axis=0)


def _empty_cuda_cache() -> None:
    if settings.OMNIVOICE_EMPTY_CACHE_AFTER_REQUEST and torch.cuda.is_available():
        torch.cuda.empty_cache()
        gc.collect()


def _seed_generation() -> None:
    seed = settings.OMNIVOICE_SEED
    random.seed(seed)
    np.random.seed(seed % (2**32 - 1))
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _is_oom_error(exc: Exception) -> bool:
    text = repr(exc).lower()
    return "outofmemoryerror" in text or "cuda out of memory" in text


def _generate_audio_for_chunks(
    model, text_chunks: list[str], voice_instruct: str | None
) -> np.ndarray:
    audio_chunks: list[np.ndarray] = []
    with torch.inference_mode():
        for text_chunk in text_chunks:
            _seed_generation()
            generated = model.generate(
                text=text_chunk,
                language=settings.OMNIVOICE_GENERATION_LANGUAGE,
                instruct=voice_instruct,
                num_step=settings.OMNIVOICE_NUM_STEP,
            )
            audio_chunks.append(_to_numpy_audio(generated[0]))

    return _concat_audio(
        audio_chunks,
        sample_rate=24000,
        pause_ms=settings.OMNIVOICE_CHUNK_PAUSE_MS,
    )


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "model_id": settings.OMNIVOICE_MODEL_ID,
        "device_map": settings.OMNIVOICE_DEVICE_MAP,
        "language": settings.OMNIVOICE_DEFAULT_LANGUAGE,
        "generation_language": settings.OMNIVOICE_GENERATION_LANGUAGE,
        "num_step": settings.OMNIVOICE_NUM_STEP,
        "seed": settings.OMNIVOICE_SEED,
        "max_text_chars_per_chunk": settings.OMNIVOICE_MAX_TEXT_CHARS_PER_CHUNK,
        "fallback_to_cpu_on_oom": settings.OMNIVOICE_FALLBACK_TO_CPU_ON_OOM,
    }


@app.post("/synthesize")
async def synthesize(payload: SynthesizeRequest):
    if payload.language.lower() != settings.OMNIVOICE_DEFAULT_LANGUAGE.lower():
        raise HTTPException(
            status_code=400, detail="Only Vietnamese synthesis is enabled"
        )

    try:
        model = get_model(settings.OMNIVOICE_DEVICE_MAP)
        text_chunks = _split_text(
            payload.text.strip(), settings.OMNIVOICE_MAX_TEXT_CHARS_PER_CHUNK
        )
        if not text_chunks:
            raise RuntimeError("Empty text after normalization")

        voice_instruct = (payload.voice_instruct or "").strip() or None

        try:
            audio = _generate_audio_for_chunks(model, text_chunks, voice_instruct)
        except Exception as exc:
            if not (settings.OMNIVOICE_FALLBACK_TO_CPU_ON_OOM and _is_oom_error(exc)):
                raise
            _empty_cuda_cache()
            cpu_model = get_model(settings.OMNIVOICE_CPU_DEVICE_MAP)
            audio = _generate_audio_for_chunks(cpu_model, text_chunks, voice_instruct)

        buffer = BytesIO()
        sf.write(buffer, audio, 24000, format="WAV")
        return Response(content=buffer.getvalue(), media_type="audio/wav")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc
    finally:
        _empty_cuda_cache()

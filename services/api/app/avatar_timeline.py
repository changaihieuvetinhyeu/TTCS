from __future__ import annotations

import audioop
import math
import wave
from io import BytesIO
from typing import Any


DEFAULT_TIMELINE_FPS = 24


def _fallback_timeline(text: str = "", fps: int = DEFAULT_TIMELINE_FPS) -> dict[str, Any]:
    word_count = len((text or "").split())
    estimated_seconds = min(max(word_count * 0.42, 1.2), 24.0)
    frame_count = max(1, int(math.ceil(estimated_seconds * fps)))
    frames = []
    for index in range(frame_count):
        phase = (index % 8) / 8
        mouth_open = 0.15 + 0.35 * math.sin(phase * math.pi)
        frames.append(
            {
                "time_ms": round(index * 1000 / fps),
                "mouth_open": round(max(0.0, min(1.0, mouth_open)), 3),
                "expression": "talking" if mouth_open > 0.18 else "neutral",
            }
        )

    return {
        "fps": fps,
        "duration_ms": round(estimated_seconds * 1000),
        "frames": frames,
        "source": "estimated_text_timing",
    }


def timeline_from_audio_bytes(
    audio_bytes: bytes,
    content_type: str | None = None,
    text: str = "",
    fps: int = DEFAULT_TIMELINE_FPS,
) -> dict[str, Any]:
    if not audio_bytes:
        return _fallback_timeline(text=text, fps=fps)

    if content_type and "wav" not in content_type.lower():
        return _fallback_timeline(text=text, fps=fps)

    try:
        with wave.open(BytesIO(audio_bytes), "rb") as wav:
            sample_rate = wav.getframerate()
            sample_width = wav.getsampwidth()
            total_frames = wav.getnframes()
            window_frames = max(1, int(sample_rate / fps))
            max_rms = float((1 << (8 * sample_width - 1)) - 1)
            frames = []
            frame_index = 0
            previous = 0.0

            while True:
                raw = wav.readframes(window_frames)
                if not raw:
                    break

                rms = audioop.rms(raw, sample_width)
                normalized = min(1.0, rms / max(max_rms * 0.22, 1.0))
                smoothed = (previous * 0.45) + (normalized * 0.55)
                previous = smoothed
                mouth_open = max(0.02, min(1.0, smoothed))
                frames.append(
                    {
                        "time_ms": round(frame_index * 1000 / fps),
                        "mouth_open": round(mouth_open, 3),
                        "expression": "talking" if mouth_open > 0.1 else "neutral",
                    }
                )
                frame_index += 1

        if not frames:
            return _fallback_timeline(text=text, fps=fps)

        return {
            "fps": fps,
            "duration_ms": round(total_frames * 1000 / sample_rate),
            "frames": frames,
            "source": "wav_rms",
        }
    except Exception:
        return _fallback_timeline(text=text, fps=fps)

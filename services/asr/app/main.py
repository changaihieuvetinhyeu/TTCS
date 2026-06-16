from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from app.config import settings

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger(__name__)

app = FastAPI(title="Clinic ASR", version="0.1.0")

_download_lock = Lock()


def _model_dir() -> Path:
    return Path(settings.ASR_MODEL_DIR)


def _required_paths() -> dict[str, Path]:
    root = _model_dir()
    return {
        "tokens": root / "tokens.txt",
        "encoder": root / "encoder.int8.onnx",
        "decoder": root / "decoder.onnx",
        "joiner": root / "joiner.int8.onnx",
    }


def _model_ready() -> bool:
    paths = _required_paths()
    return shutil.which("sherpa-onnx-offline") is not None and all(
        path.exists() for path in paths.values()
    )


def _ensure_model() -> None:
    if _model_ready():
        return

    with _download_lock:
        if _model_ready():
            return

        root = _model_dir()
        root.parent.mkdir(parents=True, exist_ok=True)

        archive_path = (
            root.parent / "sherpa-onnx-zipformer-vi-30M-int8-2026-02-09.tar.bz2"
        )
        logger.info("Downloading ASR model to %s", archive_path)
        with urllib.request.urlopen(
            settings.ASR_MODEL_DOWNLOAD_URL, timeout=settings.ASR_DOWNLOAD_TIMEOUT_SEC
        ) as response:
            with archive_path.open("wb") as sink:
                shutil.copyfileobj(response, sink)

        logger.info("Extracting ASR model archive")
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(path=root.parent)

        archive_path.unlink(missing_ok=True)

        if not _model_ready():
            raise RuntimeError(
                "ASR model download/extract completed but required files are still missing"
            )


def _convert_to_wav(input_path: Path, output_path: Path) -> None:
    subprocess.run(
        [
            settings.ASR_FFMPEG_BIN,
            "-y",
            "-i",
            str(input_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-sample_fmt",
            "s16",
            str(output_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _parse_recognition_output(stdout: str) -> dict:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}") and '"text"' in line:
            return json.loads(line)
    raise RuntimeError(f"Unable to parse ASR output: {stdout[-1500:]}")


def _run_recognizer(wav_path: Path) -> dict:
    paths = _required_paths()
    cmd = [
        "sherpa-onnx-offline",
        f"--tokens={paths['tokens']}",
        f"--encoder={paths['encoder']}",
        f"--decoder={paths['decoder']}",
        f"--joiner={paths['joiner']}",
        f"--num-threads={settings.ASR_NUM_THREADS}",
        str(wav_path),
    ]
    completed = subprocess.run(
        cmd,
        check=True,
        capture_output=True,
        text=True,
        timeout=settings.ASR_DECODE_TIMEOUT_SEC,
    )
    return _parse_recognition_output(completed.stdout)


@app.on_event("startup")
def startup() -> None:
    _ensure_model()


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok" if _model_ready() else "degraded",
        "language": settings.ASR_DEFAULT_LANGUAGE,
        "model_dir": settings.ASR_MODEL_DIR,
        "num_threads": settings.ASR_NUM_THREADS,
        "binary": shutil.which("sherpa-onnx-offline"),
        "ready": _model_ready(),
    }


@app.get("/config")
def config() -> dict:
    return {
        "enabled": True,
        "language": settings.ASR_DEFAULT_LANGUAGE,
        "mode": "offline_transcribe",
        "supports_recording_upload": True,
        "accepted_mime_types": [
            "audio/webm",
            "audio/ogg",
            "audio/wav",
            "audio/mp4",
            "audio/mpeg",
            "audio/x-m4a",
        ],
    }


@app.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str = Form(default="vi"),
) -> dict:
    if language.lower() != settings.ASR_DEFAULT_LANGUAGE.lower():
        raise HTTPException(status_code=400, detail="Only Vietnamese ASR is enabled")

    _ensure_model()

    suffix = Path(file.filename or "recording.webm").suffix or ".webm"
    started_at = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(prefix="clinic-asr-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            input_path = tmp_path / f"input{suffix}"
            wav_path = tmp_path / "normalized.wav"

            content = await file.read()
            input_path.write_bytes(content)
            _convert_to_wav(input_path, wav_path)
            result = _run_recognizer(wav_path)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip() or exc.stdout.strip() or repr(exc)
        raise HTTPException(
            status_code=500, detail=f"ASR subprocess failed: {detail}"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="ASR decode timed out") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=repr(exc)) from exc

    return {
        "text": (result.get("text") or "").strip(),
        "language": settings.ASR_DEFAULT_LANGUAGE,
        "latency_ms": round((time.perf_counter() - started_at) * 1000, 2),
        "raw": result,
    }

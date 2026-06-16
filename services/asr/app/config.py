from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_PORT: int = 8020
    LOG_LEVEL: str = "INFO"

    ASR_DEFAULT_LANGUAGE: str = "vi"
    ASR_MODEL_DOWNLOAD_URL: str = (
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
        "sherpa-onnx-zipformer-vi-30M-int8-2026-02-09.tar.bz2"
    )
    ASR_MODEL_DIR: str = "/models/asr/sherpa-onnx-zipformer-vi-30M-int8-2026-02-09"
    ASR_NUM_THREADS: int = 4
    ASR_FFMPEG_BIN: str = "ffmpeg"
    ASR_DOWNLOAD_TIMEOUT_SEC: int = 600
    ASR_DECODE_TIMEOUT_SEC: int = 180

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=True,
    )


settings = Settings()

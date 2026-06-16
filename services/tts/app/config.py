from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_PORT: int = 8010
    LOG_LEVEL: str = "INFO"

    OMNIVOICE_MODEL_ID: str = "splendor1811/omnivoice-vietnamese"
    OMNIVOICE_DEVICE_MAP: str = "cuda:0"
    OMNIVOICE_DTYPE: str = "float16"
    OMNIVOICE_DEFAULT_LANGUAGE: str = "vi"
    OMNIVOICE_GENERATION_LANGUAGE: str = "vietnamese"
    OMNIVOICE_NUM_STEP: int = 16
    OMNIVOICE_SEED: int = 1811
    OMNIVOICE_MAX_TEXT_CHARS_PER_CHUNK: int = 1800
    OMNIVOICE_CHUNK_PAUSE_MS: int = 0
    OMNIVOICE_EMPTY_CACHE_AFTER_REQUEST: bool = True
    OMNIVOICE_FALLBACK_TO_CPU_ON_OOM: bool = True
    OMNIVOICE_CPU_DEVICE_MAP: str = "cpu"

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=True,
    )


settings = Settings()

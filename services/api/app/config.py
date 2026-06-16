from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_ENV: str = "dev"
    APP_PORT: int = 8080
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str

    LLM_BASE_URL: str
    LLM_API_KEY: str
    LLM_MODEL: str

    EMBED_MODEL: str = "BAAI/bge-m3"
    RERANK_MODEL: str = "BAAI/bge-reranker-base"

    TOP_K_DEFAULT: int = 5
    DENSE_CANDIDATES: int = 20
    SPARSE_CANDIDATES: int = 20
    RERANK_TOP_N: int = 5
    ENABLE_RERANK: bool = False

    EXPOSE_DETAILED_HEALTH: bool = True

    ENABLE_TTS: bool = False
    TTS_BASE_URL: str = "http://tts:8010"
    TTS_TIMEOUT_SEC: float = 240.0
    ENABLE_ASR: bool = True
    ASR_BASE_URL: str = "http://asr:8020"
    ASR_TIMEOUT_SEC: float = 180.0
    USE_GRAPHRAG_PROXY: bool = True
    GRAPHRAG_API_BASE_URL: str = "http://graphrag-api:8090"
    API_AUTH_ENABLED: bool = False
    API_PROXY_TOKEN: str | None = None
    API_RATE_LIMIT_ENABLED: bool = False
    API_RATE_LIMIT_REQUESTS: int = 60
    API_RATE_LIMIT_WINDOW_SEC: int = 60

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=True,
    )


settings = Settings()

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_PORT: int = 8090
    LOG_LEVEL: str = "INFO"
    APP_ENV: str = "dev"

    DATABASE_URL: str | None = None
    INTENT_ROUTER_CONFIDENCE_THRESHOLD: float = 0.7
    REDIS_URL: str | None = None
    CHAT_HISTORY_ENABLED: bool = True
    CHAT_HISTORY_TOKEN_SOFT_LIMIT: int = 6000
    CHAT_HISTORY_MAX_MESSAGE_TOKENS: int = 1500
    CHAT_HISTORY_MAX_TURNS: int = 5
    CHAT_HISTORY_SESSION_TTL_SEC: int = 60 * 60 * 24 * 7
    CHAT_HISTORY_TOKEN_ENCODING: str = "o200k_base"
    ENABLE_LONGTERM_MEMORY: bool = True
    MEMORY_FACT_MAX_FACTS: int = 4
    MEMORY_FACT_RETRIEVE_LIMIT: int = 6
    CONTEXT_BUDGET_TOTAL_TOKENS: int = 2200
    CONTEXT_BUDGET_RESPONSE_RESERVE_TOKENS: int = 420
    CONTEXT_BUDGET_MEMORY_MAX_TOKENS: int = 420
    CONTEXT_BUDGET_HISTORY_MAX_TOKENS: int = 260
    CONTEXT_BUDGET_REFERENCE_MAX_TOKENS: int = 1400
    CONTEXT_BUDGET_RECENT_TURNS: int = 3

    NEO4J_URI: str = "bolt://neo4j:7687"
    NEO4J_USERNAME: str = "neo4j"
    NEO4J_PASSWORD: str
    NEO4J_DATABASE: str = "neo4j"
    UMLS_NEO4J_URI: str | None = None
    UMLS_NEO4J_USERNAME: str | None = None
    UMLS_NEO4J_PASSWORD: str | None = None
    UMLS_NEO4J_DATABASE: str | None = None
    NEO4J_VECTOR_INDEX_NAME: str = "chunk_embedding"
    NEO4J_VECTOR_DIMENSIONS: int = 1024
    NEO4J_VECTOR_SIMILARITY: str = "cosine"
    KG_CSV_PATH: str = "/app/kg.csv"
    KG_IMPORT_BATCH_SIZE: int = 5000
    KG_IMPORT_ALLOWED_ENTITY_TYPES: str | None = None
    KG_IMPORT_ALLOWED_RELATIONS: str | None = None
    UMLS_SOURCE_DIR: str | None = None
    UMLS_IMPORT_BATCH_SIZE: int = 5000
    UMLS_IMPORT_LANGS: str | None = "ENG"
    UMLS_IMPORT_ALLOWED_SABS: str | None = None
    UMLS_IMPORT_ALLOWED_RELATIONS: str | None = None
    UMLS_IMPORT_ALLOWED_SUPPRESS: str | None = "N"
    UMLS_IMPORT_SKIP_SELF_RELATIONS: bool = True
    UMLS_IMPORT_INCLUDE_DEFINITIONS: bool = True
    UMLS_IMPORT_PROGRESS_EVERY: int = 50000
    UMLS_SYNC_WIPE: bool = False

    GRAPHRAG_TOP_K: int = 5
    GRAPHRAG_CANDIDATE_MULTIPLIER: int = 20
    GRAPHRAG_MAX_GRAPH_EDGES: int = 12
    GRAPHRAG_SYNC_BATCH_SIZE: int = 200
    GRAPHRAG_SYNC_WIPE: bool = False
    RETRIEVAL_FALLBACK_ENABLED: bool = True
    RETRIEVAL_FALLBACK_MIN_KEYWORDS: int = 3
    RETRIEVAL_FALLBACK_MIN_OVERLAP: float = 0.35

    EMBED_MODEL: str = "BAAI/bge-m3"
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
    GRAPHRAG_RERANK_TOP_N: int = 20

    ENABLE_TTS: bool = False
    TTS_BASE_URL: str = "http://tts:8010"
    TTS_TIMEOUT_SEC: float = 240.0
    ENABLE_ASR: bool = True
    ASR_BASE_URL: str = "http://asr:8020"
    ASR_TIMEOUT_SEC: float = 180.0
    API_AUTH_ENABLED: bool = False
    API_PROXY_TOKEN: str | None = None
    API_RATE_LIMIT_ENABLED: bool = False
    API_RATE_LIMIT_REQUESTS: int = 60
    API_RATE_LIMIT_WINDOW_SEC: int = 60

    LLM_BASE_URL: str | None = None
    LLM_API_KEY: str | None = None
    LLM_MODEL: str | None = None
    ENABLE_ADAPTIVE_THINKING: bool = False
    ADAPTIVE_THINKING_LONG_QUERY_CHARS: int = 120
    ADAPTIVE_THINKING_MIN_GRAPH_FACTS: int = 4
    ADAPTIVE_THINKING_MIN_CONTEXT_CHARS: int = 1800
    ADAPTIVE_THINKING_MAX_REPAIR_ATTEMPTS: int = 1
    ADAPTIVE_THINKING_NON_THINK_MAX_TOKENS: int = 220
    ADAPTIVE_THINKING_THINK_MAX_TOKENS: int = 4096

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=True,
    )


settings = Settings()

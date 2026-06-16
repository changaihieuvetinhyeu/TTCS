from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URL: str
    EMBED_MODEL: str = "BAAI/bge-m3"
    KB_DIR: str = "/app/data/kb/clean"
    KB_GLOB: str = "**/*"

    CHUNK_MAX_CHARS: int = 1200
    CHUNK_OVERLAP: int = 150
    SEMANTIC_CHUNK_TARGET_TOKENS: int = 1500
    SEMANTIC_CHUNK_MAX_TOKENS: int = 1800
    SEMANTIC_CHUNK_OVERLAP_TOKENS: int = 100
    ONLY_APPROVED: bool = False
    AUTO_METADATA_MODE: str = "draft"
    AUTO_METADATA_WRITEBACK: bool = True
    INGEST_PROGRESS_REPORT_PATH: str = "/app/data/reports/ingest_progress.csv"

    ENABLE_GRAPH_EXTRACTION: bool = True
    GRAPH_LEXICON_PATH: str = "/app/data/graph/medical_lexicon.json"
    ENABLE_LLM_METADATA_INFERENCE: bool = True
    ENABLE_LLM_ENTITY_EXTRACTION: bool = True
    ENABLE_LLM_RELATION_EXTRACTION: bool = True
    INGEST_LLM_PROVIDER: str = "gemini"
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"
    GEMINI_DOCUMENT_FIRST: bool = True
    GEMINI_DOCUMENT_PARSE_MAX_OUTPUT_TOKENS: int = 16000
    GEMINI_DOCUMENT_METADATA_MAX_OUTPUT_TOKENS: int = 600
    GEMINI_DOCUMENT_TEXT_MAX_OUTPUT_TOKENS: int = 16000
    GEMINI_INTENT_ROUTER_MAX_OUTPUT_TOKENS: int = 400
    GEMINI_SEMANTIC_CHUNK_MAX_OUTPUT_TOKENS: int = 4000
    GEMINI_TRIPLET_MAX_OUTPUT_TOKENS: int = 1200
    GEMINI_PDF_TEXT_FALLBACK: bool = True
    GEMINI_PDF_MIN_TEXT_CHARS: int = 200
    GEMINI_PDF_EXTRACT_MAX_OUTPUT_TOKENS: int = 12000
    LLM_BASE_URL: str | None = None
    LLM_API_KEY: str | None = None
    LLM_MODEL: str | None = None

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=True,
    )


settings = Settings()

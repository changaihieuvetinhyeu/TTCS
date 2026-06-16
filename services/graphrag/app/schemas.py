from pydantic import BaseModel, Field, field_validator


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    rewrite_query: bool = True
    query_domain: str | None = Field(default=None, max_length=16)
    identity_id: str | None = Field(default=None, min_length=1, max_length=160)


class VisionTestRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    image_data_url: str = Field(..., min_length=32, max_length=2_500_000)


class TTSSynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=12000)
    voice_instruct: str | None = Field(default=None, max_length=200)
    language: str = Field(default="vi", min_length=2, max_length=10)


class RetrieveHit(BaseModel):
    chunk_id: int
    title: str
    category: str | None = None
    section_title: str | None = None
    section_type: str | None = None
    medical_topic: str | None = None
    is_low_value: bool | None = None
    content: str
    document_id: int
    version_id: int
    score: float
    entities: list[dict] = []


class RetrieveResponse(BaseModel):
    query: str
    top_k: int
    results: list[RetrieveHit]
    graph_facts: list[dict]
    retrieval_meta: dict


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    identity_id: str | None = Field(default=None, min_length=1, max_length=160)
    top_k: int = Field(default=5, ge=1, le=20)
    language: str | None = "vi"
    tts_enabled: bool = False
    tts_voice_instruct: str | None = Field(default=None, max_length=200)


class ChatCitation(BaseModel):
    source_id: str | None = None
    chunk_id: int
    title: str
    section_title: str | None = None
    category: str | None = None
    content: str


class ChatResponse(BaseModel):
    mode: str = "grounded_answer"
    answer: str
    session_id: str | None = None
    identity_id: str | None = None
    citations: list[ChatCitation]
    safety: dict | None = None
    graph_facts: list[dict]
    retrieval_meta: dict
    graph: dict | None = None
    tts: dict | None = None


class ChatHistoryItem(BaseModel):
    role: str
    content: str
    created_at: str | None = None
    token_count: int | None = None


class ChatHistoryResponse(BaseModel):
    enabled: bool
    session_id: str
    total_messages: int
    total_tokens: int
    messages: list[ChatHistoryItem]


class ChatHistoryClearResponse(BaseModel):
    ok: bool
    session_id: str
    cleared: bool
    memory_purged: bool = False
    session_fact_links_removed: int = 0
    memory_facts_deleted: int = 0
    identities_deleted: int = 0


class ChatAuditTurn(BaseModel):
    user_message_id: int
    assistant_message_id: int
    session_id: str
    language: str | None = None
    question: str
    answer: str
    question_token_count: int | None = None
    answer_token_count: int | None = None
    citations: list[dict] = []
    retrieval_meta: dict = {}
    tts_payload: dict | None = None
    question_created_at: str
    answer_created_at: str | None = None
    score: float | None = None
    notes: str | None = None
    score_updated_at: str | None = None


class ChatAuditListResponse(BaseModel):
    enabled: bool
    total: int
    limit: int
    offset: int
    items: list[ChatAuditTurn]


class ChatAuditScoreRequest(BaseModel):
    score: float = Field(..., ge=1, le=5)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("score")
    @classmethod
    def validate_score_step(cls, value: float) -> float:
        rounded = round(value, 1)
        if abs(value - rounded) > 1e-9:
            raise ValueError("score must use 0.1 increments")
        return rounded


class ChatAuditScoreResponse(BaseModel):
    ok: bool
    assistant_message_id: int
    session_id: str
    score: float
    notes: str | None = None
    updated_at: str | None = None


class VisionTestResponse(BaseModel):
    model: str
    answer: str


class TTSConfigResponse(BaseModel):
    enabled: bool
    language: str
    default_voice_instruct: str
    voice_options: dict


class TTSTestResponse(BaseModel):
    enabled: bool
    language: str
    voice_instruct: str
    input_text: str
    normalized_text: str
    synthesis_text: str
    content_type: str
    audio_bytes: int
    audio_base64: str
    latency_ms: float


class ASRConfigResponse(BaseModel):
    enabled: bool
    language: str
    supports_recording_upload: bool = True
    mode: str | None = None
    accepted_mime_types: list[str] | None = None


class ASRTranscribeResponse(BaseModel):
    text: str
    language: str
    latency_ms: float | None = None
    raw: dict | None = None

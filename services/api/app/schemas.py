from pydantic import BaseModel, Field


class LLMTestRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)


class VisionTestRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    image_data_url: str = Field(..., min_length=32, max_length=2_500_000)


class TTSSynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=12000)
    voice_instruct: str | None = Field(default=None, max_length=200)
    language: str = Field(default="vi", min_length=2, max_length=10)


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    identity_id: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = None
    language: str | None = "vi"


class RetrieveHit(BaseModel):
    chunk_id: int
    title: str
    category: str | None = None
    section_title: str | None = None
    content: str
    document_id: int
    version_id: int
    source: str | None = None
    dense_score: float | None = None
    sparse_score: float | None = None
    fusion_score: float | None = None
    rerank_score: float | None = None


class RetrieveResponse(BaseModel):
    trace_id: str
    query: str
    top_k: int
    results: list[RetrieveHit]
    retrieval_meta: dict


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    identity_id: str | None = Field(default=None, min_length=1, max_length=160)
    top_k: int = Field(default=5, ge=1, le=20)
    language: str | None = "vi"
    tts_enabled: bool = False
    tts_voice_instruct: str | None = Field(default=None, max_length=200)


class VTuberAssistantRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    identity_id: str | None = Field(default=None, min_length=1, max_length=160)
    top_k: int = Field(default=5, ge=1, le=20)
    language: str | None = "vi"
    tts_enabled: bool = True
    tts_voice_instruct: str | None = Field(default=None, max_length=200)


class VTuberSpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    language: str | None = "vi"
    tts_voice_instruct: str | None = Field(default=None, max_length=200)


class ChatCitation(BaseModel):
    source_id: str
    chunk_id: int
    title: str
    section_title: str | None = None
    category: str | None = None
    content: str


class ChatResponse(BaseModel):
    mode: str
    answer: str
    session_id: str | None = None
    identity_id: str | None = None
    citations: list[ChatCitation]
    safety: dict
    retrieval_meta: dict | None = None
    graph: dict | None = None
    tts: dict | None = None


class AvatarTimelineFrame(BaseModel):
    time_ms: int
    mouth_open: float = Field(..., ge=0.0, le=1.0)
    expression: str = "neutral"


class AvatarTimeline(BaseModel):
    fps: int
    duration_ms: int
    frames: list[AvatarTimelineFrame]
    source: str


class VTuberAssistantResponse(BaseModel):
    mode: str
    answer: str
    session_id: str | None = None
    identity_id: str | None = None
    citations: list[ChatCitation]
    safety: dict
    retrieval_meta: dict | None = None
    graph: dict | None = None
    tts: dict | None = None
    avatar_timeline: AvatarTimeline | None = None
    disclaimer: str
    emergency_notice: str | None = None
    clinic_info: dict


class VTuberSpeakResponse(BaseModel):
    mode: str = "custom_tts"
    input_text: str
    normalized_text: str
    tts: dict
    avatar_timeline: AvatarTimeline | None = None
    latency_ms: float


class ChatHistoryClearResponse(BaseModel):
    ok: bool
    session_id: str
    cleared: bool
    memory_purged: bool = False
    session_fact_links_removed: int = 0
    memory_facts_deleted: int = 0
    identities_deleted: int = 0


class VisionTestResponse(BaseModel):
    model: str
    answer: str


class TTSConfigResponse(BaseModel):
    enabled: bool
    language: str
    default_voice_instruct: str
    voice_options: dict


class TTSSynthesizeResponse(BaseModel):
    ok: bool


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

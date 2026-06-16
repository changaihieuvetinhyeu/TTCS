export type ChatCitation = {
  source_id: string;
  chunk_id: number;
  title: string;
  section_title?: string | null;
  category?: string | null;
  content: string;
};

export type ChatResponse = {
  mode: string;
  answer: string;
  session_id?: string | null;
  citations: ChatCitation[];
  safety: {
    red_flag: boolean;
    matched_rules: string[];
    requires_handoff: boolean;
  };
  retrieval_meta?: Record<string, any>;
  graph?: Record<string, any> | null;
  tts?: {
    enabled?: boolean;
    content_type?: string;
    audio_base64?: string;
    voice_instruct?: string | null;
    error?: string;
  } | null;
};

export type AvatarTimelineFrame = {
  time_ms: number;
  mouth_open: number;
  expression: "neutral" | "talking" | string;
};

export type AvatarTimeline = {
  fps: number;
  duration_ms: number;
  frames: AvatarTimelineFrame[];
  source: string;
};

export type VTuberAssistantResponse = {
  mode: string;
  answer: string;
  session_id?: string | null;
  identity_id?: string | null;
  citations: ChatCitation[];
  safety: ChatResponse["safety"];
  retrieval_meta?: Record<string, any> | null;
  graph?: Record<string, any> | null;
  tts?: {
    enabled?: boolean;
    content_type?: string;
    audio_base64?: string;
    voice_instruct?: string | null;
    normalized_text?: string;
    error?: string;
  } | null;
  avatar_timeline?: AvatarTimeline | null;
  disclaimer: string;
  emergency_notice?: string | null;
  clinic_info: {
    name?: string;
    role?: string;
    appointment_hint?: string;
    safety_scope?: string[];
    [key: string]: any;
  };
};

export type VTuberSpeakResponse = {
  mode: "custom_tts" | string;
  input_text: string;
  normalized_text: string;
  tts: {
    enabled?: boolean;
    content_type?: string;
    audio_base64?: string;
    voice_instruct?: string | null;
    normalized_text?: string;
    error?: string;
  };
  avatar_timeline?: AvatarTimeline | null;
  latency_ms: number;
};

export type ChatAttachment = {
  kind: "image";
  name: string;
  dataUrl?: string;
  width?: number;
  height?: number;
  bytes?: number;
};

export type UIMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: ChatCitation[];
  safety?: ChatResponse["safety"];
  retrievalMeta?: ChatResponse["retrieval_meta"];
  graph?: ChatResponse["graph"];
  tts?: ChatResponse["tts"];
  status?: "ready" | "thinking" | "streaming";
  attachment?: ChatAttachment;
  feedback?: "like" | "dislike" | null;
};

export type ChatHistoryItem = {
  role: "user" | "assistant";
  content: string;
  created_at?: string | null;
  token_count?: number | null;
};

export type ChatHistoryResponse = {
  enabled: boolean;
  session_id: string;
  total_messages: number;
  total_tokens: number;
  messages: ChatHistoryItem[];
};

export type ChatAuditRatingStatus = "rated" | "unrated";

export type ChatAuditTurn = {
  user_message_id: number;
  assistant_message_id: number;
  session_id: string;
  language?: string | null;
  question: string;
  answer: string;
  question_token_count?: number | null;
  answer_token_count?: number | null;
  citations: Record<string, any>[];
  retrieval_meta: Record<string, any>;
  tts_payload?: Record<string, any> | null;
  question_created_at: string;
  answer_created_at?: string | null;
  score?: number | null;
  notes?: string | null;
  score_updated_at?: string | null;
};

export type ChatAuditListResponse = {
  enabled: boolean;
  total: number;
  limit: number;
  offset: number;
  items: ChatAuditTurn[];
};

export type ChatAuditScoreResponse = {
  ok: boolean;
  assistant_message_id: number;
  session_id: string;
  score: number;
  notes?: string | null;
  updated_at?: string | null;
};

export type VisionTestResponse = {
  model: string;
  answer: string;
};

export type TTSOption = {
  value: string;
  label: string;
};

export type TTSConfig = {
  enabled: boolean;
  language: string;
  default_voice_instruct: string;
  voice_options: {
    gender: TTSOption[];
    age: TTSOption[];
    pitch: TTSOption[];
    style: TTSOption[];
  };
};

export type TTSSettings = {
  gender: string;
  age: string;
  pitch: string;
  style: string;
};

export type TTSTestResponse = {
  enabled: boolean;
  language: string;
  voice_instruct: string;
  input_text: string;
  normalized_text: string;
  synthesis_text: string;
  content_type: string;
  audio_bytes: number;
  audio_base64: string;
  latency_ms: number;
};

export type ASRConfig = {
  enabled: boolean;
  language: string;
  supports_recording_upload: boolean;
  mode?: string | null;
  accepted_mime_types?: string[] | null;
};

export type ASRTranscribeResponse = {
  text: string;
  language: string;
  latency_ms?: number | null;
  raw?: Record<string, any> | null;
};

export type SpringUserProfile = {
  id?: number | null;
  fullName?: string | null;
  email?: string | null;
  phone?: string | null;
  role?: string | null;
  gender?: string | null;
  birthDate?: string | null;
  address?: string | null;
  idNumber?: string | null;
  enabled?: boolean | null;
};

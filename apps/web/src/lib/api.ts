import type {
  ASRConfig,
  ASRTranscribeResponse,
  ChatAuditListResponse,
  ChatAuditRatingStatus,
  ChatAuditScoreResponse,
  ChatHistoryResponse,
  ChatResponse,
  TTSConfig,
  TTSTestResponse,
  VTuberAssistantResponse,
  VTuberSpeakResponse,
  VisionTestResponse,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL?.trim() || "/api";

export async function sendChat(payload: {
  question: string;
  sessionId?: string;
  identityId?: string;
  top_k?: number;
  language?: string;
  ttsEnabled?: boolean;
  ttsVoiceInstruct?: string;
}): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      question: payload.question,
      session_id: payload.sessionId,
      identity_id: payload.identityId,
      top_k: payload.top_k ?? 5,
      language: payload.language ?? "vi",
      tts_enabled: payload.ttsEnabled ?? false,
      tts_voice_instruct: payload.ttsVoiceInstruct,
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /chat");
  }

  return res.json();
}

export async function sendVTuberMedicalAssistant(payload: {
  question: string;
  sessionId?: string;
  identityId?: string;
  top_k?: number;
  language?: string;
  ttsEnabled?: boolean;
  ttsVoiceInstruct?: string;
}): Promise<VTuberAssistantResponse> {
  const res = await fetch(`${API_BASE}/vtuber/medical-assistant`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      question: payload.question,
      session_id: payload.sessionId,
      identity_id: payload.identityId,
      top_k: payload.top_k ?? 5,
      language: payload.language ?? "vi",
      tts_enabled: payload.ttsEnabled ?? true,
      tts_voice_instruct: payload.ttsVoiceInstruct,
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /vtuber/medical-assistant");
  }

  return res.json();
}

export async function sendVTuberSpeak(payload: {
  text: string;
  language?: string;
  ttsVoiceInstruct?: string;
}): Promise<VTuberSpeakResponse> {
  const res = await fetch(`${API_BASE}/vtuber/speak`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      text: payload.text,
      language: payload.language ?? "vi",
      tts_voice_instruct: payload.ttsVoiceInstruct,
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /vtuber/speak");
  }

  return res.json();
}

export async function fetchChatHistory(sessionId: string): Promise<ChatHistoryResponse> {
  const res = await fetch(`${API_BASE}/chat/history?session_id=${encodeURIComponent(sessionId)}`);

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /chat/history");
  }

  return res.json();
}

export async function clearChatHistory(
  sessionId: string,
  options: { purgeMemory?: boolean } = {},
): Promise<{
  ok: boolean;
  session_id: string;
  cleared: boolean;
  memory_purged: boolean;
  session_fact_links_removed: number;
  memory_facts_deleted: number;
  identities_deleted: number;
}> {
  const params = new URLSearchParams();
  params.set("session_id", sessionId);
  params.set("purge_memory", String(options.purgeMemory ?? true));
  const res = await fetch(`${API_BASE}/chat/history?${params.toString()}`, {
    method: "DELETE",
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to clear /chat/history");
  }

  return res.json();
}

export async function fetchChatAuditTurns(payload: {
  limit?: number;
  offset?: number;
  sessionId?: string;
  ratingStatus?: ChatAuditRatingStatus | "";
} = {}): Promise<ChatAuditListResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(payload.limit ?? 50));
  params.set("offset", String(payload.offset ?? 0));
  if (payload.sessionId?.trim()) params.set("session_id", payload.sessionId.trim());
  if (payload.ratingStatus) params.set("rating_status", payload.ratingStatus);

  const res = await fetch(`${API_BASE}/audit/chat-turns?${params.toString()}`);

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /audit/chat-turns");
  }

  return res.json();
}

export async function scoreChatAuditTurn(payload: {
  assistantMessageId: number;
  score: number;
  notes?: string;
}): Promise<ChatAuditScoreResponse> {
  const res = await fetch(`${API_BASE}/audit/chat-turns/${payload.assistantMessageId}/score`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      score: payload.score,
      notes: payload.notes?.trim() || null,
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to score audit turn");
  }

  return res.json();
}

export async function sendVisionTest(payload: {
  prompt: string;
  imageDataUrl: string;
}): Promise<VisionTestResponse> {
  const res = await fetch(`${API_BASE}/vision/test`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      prompt: payload.prompt,
      image_data_url: payload.imageDataUrl,
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /vision/test");
  }

  return res.json();
}

export async function fetchTTSConfig(): Promise<TTSConfig> {
  const res = await fetch(`${API_BASE}/tts/config`);

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /tts/config");
  }

  return res.json();
}

export async function fetchASRConfig(): Promise<ASRConfig> {
  const res = await fetch(`${API_BASE}/asr/config`);

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /asr/config");
  }

  return res.json();
}

export async function transcribeAudio(payload: {
  blob: Blob;
  filename?: string;
  language?: string;
}): Promise<ASRTranscribeResponse> {
  const formData = new FormData();
  formData.append("file", payload.blob, payload.filename ?? "recording.webm");
  formData.append("language", payload.language ?? "vi");

  const res = await fetch(`${API_BASE}/asr/transcribe`, {
    method: "POST",
    body: formData,
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /asr/transcribe");
  }

  return res.json();
}

export async function synthesizeSpeech(payload: {
  text: string;
  voiceInstruct?: string;
  language?: string;
}): Promise<Blob> {
  const res = await fetch(`${API_BASE}/tts/synthesize`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      text: payload.text,
      voice_instruct: payload.voiceInstruct,
      language: payload.language ?? "vi",
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /tts/synthesize");
  }

  return res.blob();
}

export async function testTTS(payload: {
  text: string;
  voiceInstruct?: string;
  language?: string;
}): Promise<TTSTestResponse> {
  const res = await fetch(`${API_BASE}/tts/test`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      text: payload.text,
      voice_instruct: payload.voiceInstruct,
      language: payload.language ?? "vi",
    }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Failed to call /tts/test");
  }

  return res.json();
}

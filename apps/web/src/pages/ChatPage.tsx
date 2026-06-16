import { useEffect, useMemo, useRef, useState } from "react";
import AuditPanel from "../components/AuditPanel";
import ChatInput from "../components/ChatInput";
import MessageBubble from "../components/MessageBubble";
import TTSTester from "../components/TTSTester";
import TTSSettingsPanel, { buildVoiceInstruct } from "../components/TTSSettingsPanel";
import { clearChatHistory, fetchASRConfig, fetchChatAuditTurns, fetchTTSConfig, sendChat, sendVisionTest } from "../lib/api";
import { fetchSpringProfile, getSpringRoleLabel, springLogout } from "../lib/springAuth";
import type { ASRConfig, ChatAttachment, ChatAuditTurn, SpringUserProfile, TTSConfig, TTSSettings, UIMessage } from "../lib/types";
import fullLogo from "../../images/FullLogo.png";
import iconImage from "../../images/Icon.png";

function makeId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

const TTS_ENABLED_KEY = "clinic_tts_enabled";
const TTS_SETTINGS_KEY = "clinic_tts_settings";
const CHAT_SESSIONS_KEY = "clinic_chat_sessions_v2";
const ACTIVE_CHAT_SESSION_KEY_PREFIX = "clinic_chat_active_session_id_v3";
const DEFAULT_SESSION_TITLE = "Cuộc trò chuyện mới";
const DEFAULT_IMAGE_PROMPT = "Mô tả ảnh này bằng tiếng Việt và nêu các chi tiết đáng chú ý.";
const GRAFANA_DASHBOARD_URL =
  import.meta.env.VITE_GRAFANA_URL?.trim() ||
  "http://localhost:3001/d/clinic-docker-containers/clinic-docker-containers";
const SUGGESTED_QUESTIONS = [
  "Tóm tắt giúp tôi các điểm quan trọng của kết quả xét nghiệm máu gần đây.",
  "Nếu đau họng kèm sốt nhẹ trong 2 ngày thì nên theo dõi những dấu hiệu nào?",
  "So sánh giúp tôi công dụng và lưu ý của hai loại thuốc tôi đang dùng.",
  "Hãy gợi ý các câu hỏi nên hỏi bác sĩ trong buổi tái khám sắp tới.",
];

type ChatSession = {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  ownerKey: string;
  ownerName: string;
  ownerRole: string;
  messages: UIMessage[];
};

type ChatUser = {
  id: number | null;
  fullName: string;
  role: string;
  roleLabel: string;
  ownerKey: string;
  avatarLetter: string;
  isLoggedIn: boolean;
};

type ActiveView = "chat" | "tts-test";

function makeGuestUser(): ChatUser {
  return {
    id: null,
    fullName: "Khách",
    role: "GUEST",
    roleLabel: "Khách",
    ownerKey: "guest",
    avatarLetter: "K",
    isLoggedIn: false,
  };
}

function normalizeSpringUser(profile: SpringUserProfile | null): ChatUser {
  if (!profile) {
    return makeGuestUser();
  }

  const fullName = profile.fullName?.trim() || "Người dùng";
  const role = (profile.role || "GUEST").toUpperCase();

  return {
    id: Number.isFinite(Number(profile.id)) ? Number(profile.id) : null,
    fullName,
    role,
    roleLabel: getSpringRoleLabel(role),
    ownerKey: profile.id != null ? `user:${profile.id}:${role}` : `user:${fullName}:${role}`,
    avatarLetter: fullName.charAt(0).toUpperCase() || "U",
    isLoggedIn: true,
  };
}

function sanitizeIdentitySegment(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "_")
    .replace(/[^a-z0-9:_-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^[:_-]+|[:_-]+$/g, "");
}

function buildIdentityId(user: ChatUser, sessionId: string) {
  const safeSessionId = sanitizeIdentitySegment(sessionId) || "anonymous";
  if (!user.isLoggedIn) {
    return `guest_session:${safeSessionId}`;
  }

  const rolePrefix = sanitizeIdentitySegment(user.role) || "user";
  if (user.id != null) {
    return `${rolePrefix}:${user.id}`;
  }

  const fallbackSubject =
    sanitizeIdentitySegment(user.ownerKey) ||
    sanitizeIdentitySegment(user.fullName) ||
    safeSessionId;
  return `${rolePrefix}:${fallbackSubject}`;
}

function getActiveSessionStorageKey(ownerKey: string) {
  return `${ACTIVE_CHAT_SESSION_KEY_PREFIX}:${ownerKey}`;
}

function createEmptySession(owner: ChatUser): ChatSession {
  const now = new Date().toISOString();
  return {
    id:
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : makeId(),
    title: DEFAULT_SESSION_TITLE,
    createdAt: now,
    updatedAt: now,
    ownerKey: owner.ownerKey,
    ownerName: owner.fullName,
    ownerRole: owner.role,
    messages: [],
  };
}

function normalizeMessage(raw: any): UIMessage {
  return {
    id: typeof raw?.id === "string" ? raw.id : makeId(),
    role: raw?.role === "assistant" ? "assistant" : "user",
    content: typeof raw?.content === "string" ? raw.content : "",
    citations: Array.isArray(raw?.citations) ? raw.citations : undefined,
    safety: raw?.safety ?? undefined,
    tts: raw?.tts ?? undefined,
    attachment:
      raw?.attachment?.kind === "image"
        ? {
          kind: "image",
          name: typeof raw.attachment.name === "string" ? raw.attachment.name : "image",
          dataUrl: typeof raw.attachment.dataUrl === "string" ? raw.attachment.dataUrl : undefined,
          width: typeof raw.attachment.width === "number" ? raw.attachment.width : undefined,
          height: typeof raw.attachment.height === "number" ? raw.attachment.height : undefined,
          bytes: typeof raw.attachment.bytes === "number" ? raw.attachment.bytes : undefined,
        }
        : undefined,
    feedback: raw?.feedback === "like" || raw?.feedback === "dislike" ? raw.feedback : null,
  };
}

function readStoredSessions(): ChatSession[] {
  if (typeof window === "undefined") return [];

  try {
    const raw = window.localStorage.getItem(CHAT_SESSIONS_KEY);
    if (!raw) return [];

    const parsed = JSON.parse(raw) as any[];
    if (!Array.isArray(parsed)) return [];

    return parsed
      .map((session) => ({
        id: typeof session?.id === "string" ? session.id : makeId(),
        title:
          typeof session?.title === "string" && session.title.trim()
            ? session.title.trim()
            : DEFAULT_SESSION_TITLE,
        createdAt: typeof session?.createdAt === "string" ? session.createdAt : new Date().toISOString(),
        updatedAt: typeof session?.updatedAt === "string" ? session.updatedAt : new Date().toISOString(),
        ownerKey:
          typeof session?.ownerKey === "string" && session.ownerKey.trim()
            ? session.ownerKey.trim()
            : "guest",
        ownerName:
          typeof session?.ownerName === "string" && session.ownerName.trim()
            ? session.ownerName.trim()
            : "Khách",
        ownerRole:
          typeof session?.ownerRole === "string" && session.ownerRole.trim()
            ? session.ownerRole.trim().toUpperCase()
            : "GUEST",
        messages: Array.isArray(session?.messages) ? session.messages.map(normalizeMessage) : [],
      }))
      .sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt));
  } catch {
    return [];
  }
}

function summarizeSessionTitle(question: string) {
  const normalized = question.replace(/\s+/g, " ").trim();
  if (!normalized) return DEFAULT_SESSION_TITLE;

  const sentence = normalized.split(/[.!?]/)[0]?.trim() || normalized;
  const words = sentence.split(" ");
  const summary = words.slice(0, 8).join(" ");
  return `${summary}${sentence.length > summary.length ? "..." : ""}`;
}

function sortSessions(sessions: ChatSession[]) {
  return [...sessions].sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt));
}

function formatSessionTime(iso: string) {
  try {
    return new Intl.DateTimeFormat("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      day: "2-digit",
      month: "2-digit",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

function getSessionGroupLabel(iso: string) {
  const updatedAt = new Date(iso);
  const today = new Date();
  const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const startOfUpdated = new Date(updatedAt.getFullYear(), updatedAt.getMonth(), updatedAt.getDate());
  const diffDays = Math.round((startOfToday.getTime() - startOfUpdated.getTime()) / 86400000);

  if (diffDays <= 0) return "Hôm nay";
  if (diffDays === 1) return "Hôm qua";
  if (diffDays < 7) return "7 ngày gần đây";
  return "Cũ hơn";
}

export default function ChatPage() {
  const [currentUser, setCurrentUser] = useState<ChatUser>(makeGuestUser);
  const [authResolved, setAuthResolved] = useState(false);
  const [allSessions, setAllSessions] = useState<ChatSession[]>(readStoredSessions);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [ttsConfig, setTTSConfig] = useState<TTSConfig | null>(null);
  const [ttsSettings, setTTSSettings] = useState<TTSSettings | null>(null);
  const [ttsUserEnabled, setTTSUserEnabled] = useState(false);
  const [asrConfig, setAsrConfig] = useState<ASRConfig | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(
    typeof window !== "undefined" ? window.innerWidth >= 960 : true,
  );
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);
  const [activeView, setActiveView] = useState<ActiveView>("chat");
  const [exportingAudit, setExportingAudit] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(() => {
    if (typeof window !== "undefined") {
      return document.documentElement.classList.contains("dark");
    }
    return false;
  });
  const [autoScrollEnabled, setAutoScrollEnabled] = useState(true);
  const scrollViewportRef = useRef<HTMLDivElement | null>(null);
  const userMenuRef = useRef<HTMLDivElement | null>(null);

  // Sync gradient CSS vars on mount (for dark mode persistence)
  useEffect(() => {
    if (darkMode) {
      document.documentElement.style.setProperty("--input-fade-from", "#131314");
      document.documentElement.style.setProperty("--input-fade-via", "rgba(19,19,20,0.8)");
    } else {
      document.documentElement.style.setProperty("--input-fade-from", "#f7fafe");
      document.documentElement.style.setProperty("--input-fade-via", "rgba(247,250,254,0.8)");
    }
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function loadTTSConfig() {
      try {
        const config = await fetchTTSConfig();
        if (cancelled) return;

        setTTSConfig(config);
        const defaultSettings: TTSSettings = {
          gender: config.voice_options.gender[0]?.value ?? "female",
          age: config.voice_options.age[0]?.value ?? "young adult",
          pitch: config.voice_options.pitch[1]?.value ?? "moderate pitch",
          style: config.voice_options.style[0]?.value ?? "",
        };

        const storedEnabled = window.localStorage.getItem(TTS_ENABLED_KEY);
        const storedSettings = window.localStorage.getItem(TTS_SETTINGS_KEY);

        setTTSUserEnabled(storedEnabled === "true");

        if (storedSettings) {
          try {
            const parsed = JSON.parse(storedSettings) as Partial<TTSSettings>;
            setTTSSettings({
              gender: parsed.gender || defaultSettings.gender,
              age: parsed.age || defaultSettings.age,
              pitch: parsed.pitch || defaultSettings.pitch,
              style: parsed.style || defaultSettings.style,
            });
            return;
          } catch {
            // ignore and fall back to defaults
          }
        }

        setTTSSettings(defaultSettings);
      } catch {
        if (!cancelled) {
          setTTSConfig(null);
          setTTSSettings(null);
        }
      }
    }

    async function loadASRConfig() {
      try {
        const config = await fetchASRConfig();
        if (!cancelled) {
          setAsrConfig(config);
        }
      } catch {
        if (!cancelled) {
          setAsrConfig(null);
        }
      }
    }

    void loadTTSConfig();
    void loadASRConfig();

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    window.localStorage.setItem(TTS_ENABLED_KEY, String(ttsUserEnabled));
  }, [ttsUserEnabled]);

  useEffect(() => {
    if (!ttsSettings) return;
    window.localStorage.setItem(TTS_SETTINGS_KEY, JSON.stringify(ttsSettings));
  }, [ttsSettings]);

  useEffect(() => {
    let alive = true;

    async function syncSpringAuth() {
      try {
        const profile = await fetchSpringProfile();
        if (!alive) return;
        setCurrentUser(normalizeSpringUser(profile));
      } catch {
        if (!alive) return;
        setCurrentUser(makeGuestUser());
      } finally {
        if (alive) {
          setAuthResolved(true);
        }
      }
    }

    void syncSpringAuth();

    function handleFocus() {
      void syncSpringAuth();
    }

    window.addEventListener("focus", handleFocus);
    return () => {
      alive = false;
      window.removeEventListener("focus", handleFocus);
    };
  }, []);

  useEffect(() => {
    try {
      const serialized = JSON.stringify(
        allSessions.map((session) => ({
          ...session,
          messages: session.messages
            .filter((message) => message.status !== "thinking")
            .map((message) => ({
              id: message.id,
              role: message.role,
              content: message.content,
              citations: message.citations,
              safety: message.safety,
              tts: message.tts
                ? {
                    enabled: message.tts.enabled,
                    voice_instruct: message.tts.voice_instruct,
                    error: message.tts.error,
                  }
                : undefined,
              attachment: message.attachment
                ? {
                    ...message.attachment,
                    dataUrl:
                      message.attachment.dataUrl &&
                      message.attachment.dataUrl.length <= 280000
                        ? message.attachment.dataUrl
                        : undefined,
                  }
                : undefined,
              feedback: message.feedback ?? null,
            })),
        })),
      );
      window.localStorage.setItem(CHAT_SESSIONS_KEY, serialized);
    } catch {
      // ignore persistence failures
    }
  }, [allSessions]);

  const sessions = useMemo(
    () => sortSessions(allSessions.filter((session) => session.ownerKey === currentUser.ownerKey)),
    [allSessions, currentUser.ownerKey],
  );

  useEffect(() => {
    if (!authResolved) return;

    if (!sessions.length) {
      const nextSession = createEmptySession(currentUser);
      setAllSessions((prev) => sortSessions([...prev, nextSession]));
      setCurrentSessionId(nextSession.id);
      return;
    }

    const storedCurrentId = window.localStorage.getItem(getActiveSessionStorageKey(currentUser.ownerKey));
    const nextSessionId =
      storedCurrentId && sessions.some((session) => session.id === storedCurrentId)
        ? storedCurrentId
        : sessions[0].id;

    if (nextSessionId !== currentSessionId) {
      setCurrentSessionId(nextSessionId);
    }
  }, [authResolved, currentSessionId, currentUser, sessions]);

  useEffect(() => {
    if (!currentSessionId) return;
    window.localStorage.setItem(getActiveSessionStorageKey(currentUser.ownerKey), currentSessionId);
  }, [currentSessionId, currentUser.ownerKey]);

  useEffect(() => {
    if (!userMenuOpen) return undefined;

    function handlePointerDown(event: MouseEvent) {
      if (!userMenuRef.current?.contains(event.target as Node)) {
        setUserMenuOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setUserMenuOpen(false);
      }
    }

    window.addEventListener("mousedown", handlePointerDown);
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("mousedown", handlePointerDown);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [userMenuOpen]);

  useEffect(() => {
    if (!sessions.length) return;

    if (currentSessionId && sessions.some((session) => session.id === currentSessionId)) {
      return;
    }

    setCurrentSessionId(sessions[0].id);
  }, [currentSessionId, sessions]);

  useEffect(() => {
    if (!settingsOpen) return undefined;

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setSettingsOpen(false);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [settingsOpen]);

  const ttsAvailable = Boolean(ttsConfig?.enabled);
  const ttsActive = ttsAvailable && ttsUserEnabled;
  const currentSession =
    sessions.find((session) => session.id === currentSessionId) ?? sessions[0] ?? null;
  const currentMessages = currentSession?.messages ?? [];

  const groupedSessions = useMemo(() => {
    const groups = new Map<string, ChatSession[]>();
    sortSessions(sessions).forEach((session) => {
      const label = getSessionGroupLabel(session.updatedAt);
      const existing = groups.get(label) ?? [];
      existing.push(session);
      groups.set(label, existing);
    });
    return Array.from(groups.entries());
  }, [sessions]);

  useEffect(() => {
    if (!autoScrollEnabled) return;
    const viewport = scrollViewportRef.current;
    if (!viewport) return;

    viewport.scrollTo({
      top: viewport.scrollHeight,
      behavior: "auto",
    });
  }, [autoScrollEnabled, currentMessages]);

  function updateSession(sessionId: string, updater: (session: ChatSession) => ChatSession) {
    setAllSessions((prev) =>
      sortSessions(prev.map((session) => (session.id === sessionId ? updater(session) : session))),
    );
  }

  function scrollToBottom(smooth = true) {
    const viewport = scrollViewportRef.current;
    if (!viewport) return;

    viewport.scrollTo({
      top: viewport.scrollHeight,
      behavior: smooth ? "smooth" : "auto",
    });
    setAutoScrollEnabled(true);
  }

  function handleScroll() {
    const viewport = scrollViewportRef.current;
    if (!viewport) return;

    const distanceToBottom = viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight;
    setAutoScrollEnabled(distanceToBottom < 96);
  }

  function handleCreateSession() {
    if (loading) return;
    setActiveView("chat");

    if (currentSession && currentSession.messages.length === 0) {
      setAutoScrollEnabled(true);
      scrollToBottom(false);
      return;
    }

    const nextSession = createEmptySession(currentUser);
    setAllSessions((prev) => sortSessions([nextSession, ...prev]));
    setCurrentSessionId(nextSession.id);
    setAutoScrollEnabled(true);
    if (typeof window !== "undefined" && window.innerWidth < 960) {
      setSidebarOpen(false);
    }
  }

  function handleSelectSession(sessionId: string) {
    if (loading) return;
    setActiveView("chat");
    setCurrentSessionId(sessionId);
    setAutoScrollEnabled(true);
    if (typeof window !== "undefined" && window.innerWidth < 960) {
      setSidebarOpen(false);
    }
    requestAnimationFrame(() => scrollToBottom(false));
  }

  async function handleClearConversation() {
    if (!currentSession || loading) return;
    try {
      await clearChatHistory(currentSession.id, { purgeMemory: true });
    } catch (err: any) {
      window.alert(err?.message ?? "Không thể xóa hội thoại trên backend.");
      return;
    }

    updateSession(currentSession.id, (session) => ({
      ...session,
      title: DEFAULT_SESSION_TITLE,
      updatedAt: new Date().toISOString(),
      messages: [],
    }));
    setAutoScrollEnabled(true);
  }

  async function handleDeleteSession(sessionId: string) {
    if (loading) return;
    try {
      await clearChatHistory(sessionId, { purgeMemory: true });
    } catch (err: any) {
      window.alert(err?.message ?? "Không thể xóa session trên backend.");
      return;
    }

    setAllSessions((prev) => {
      const remaining = prev.filter((session) => session.id !== sessionId);
      const remainingForUser = remaining.filter((session) => session.ownerKey === currentUser.ownerKey);

      if (!remainingForUser.length) {
        const nextSession = createEmptySession(currentUser);
        setCurrentSessionId(nextSession.id);
        return sortSessions([...remaining, nextSession]);
      }

      if (currentSessionId === sessionId) {
        setCurrentSessionId(remainingForUser[0].id);
      }

      return sortSessions(remaining);
    });
    setAutoScrollEnabled(true);
  }

  function handleFeedback(messageId: string, feedback: "like" | "dislike") {
    if (!currentSession) return;

    updateSession(currentSession.id, (session) => ({
      ...session,
      messages: session.messages.map((message) =>
        message.id === messageId
          ? {
            ...message,
        feedback: message.feedback === feedback ? null : feedback,
          }
          : message,
      ),
    }));
  }

  async function handleLogout() {
    try {
      await springLogout();
    } catch {
      // Fall through to local reset even if the Spring API is unavailable.
    } finally {
      setUserMenuOpen(false);
      setAuditOpen(false);
      setCurrentUser(makeGuestUser());
      setAuthResolved(true);
    }
  }

  function handleOpenGrafana() {
    setUserMenuOpen(false);
    window.open(GRAFANA_DASHBOARD_URL, "_blank", "noopener,noreferrer");
  }

  function handleExportDpoFeedbackCsv() {
    if (currentUser.role !== "ADMIN") return;

    const rows = allSessions.flatMap((session) =>
      session.messages
        .filter(
          (message) =>
            message.role === "assistant" &&
            message.status !== "thinking" &&
            (message.feedback === "like" || message.feedback === "dislike") &&
            message.content.trim(),
        )
        .map((message) => ({
          response: message.content.trim(),
          feedback: message.feedback as "like" | "dislike",
        })),
    );

    if (!rows.length) {
      window.alert("Chưa có phản hồi like/dislike nào để xuất.");
      return;
    }

    const escapeCsv = (value: unknown) => `"${String(value ?? "").replace(/"/g, "\"\"")}"`;
    const csv = [
      ["response", "feedback"].join(","),
      ...rows.map((row) => [row.response, row.feedback].map(escapeCsv).join(",")),
    ].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `dpo-feedback-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    setUserMenuOpen(false);
  }

  async function handleExportAuditCsv() {
    if (currentUser.role !== "ADMIN") return;

    setExportingAudit(true);
    try {
      const limit = 200;
      let offset = 0;
      let total = 0;
      const rows: ChatAuditTurn[] = [];

      do {
        const page = await fetchChatAuditTurns({ limit, offset });
        rows.push(...page.items);
        total = page.total;
        offset += page.items.length;
        if (!page.items.length) break;
      } while (offset < total);

      const escapeCsv = (value: unknown) => `"${String(value ?? "").replace(/"/g, "\"\"")}"`;
      const header = [
        "session_id",
        "question_created_at",
        "assistant_message_id",
        "question",
        "answer",
        "score",
        "notes",
        "citations_json",
        "retrieval_meta_json",
      ];
      const lines = rows.map((item) =>
        [
          item.session_id,
          item.question_created_at,
          item.assistant_message_id,
          item.question,
          item.answer,
          item.score ?? "",
          item.notes ?? "",
          JSON.stringify(item.citations ?? []),
          JSON.stringify(item.retrieval_meta ?? {}),
        ]
          .map(escapeCsv)
          .join(","),
      );
      const csv = [header.join(","), ...lines].join("\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `chat-audit-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.csv`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      window.alert(err?.message ?? "Không xuất được file audit CSV.");
    } finally {
      setExportingAudit(false);
    }
  }

  // ── Liquid Streaming Engine (Micro-Updates) ──
  // Uses requestAnimationFrame for a buttery-smooth, continuous text flow.
  // Pushes exactly 1-2 characters per frame at ~60fps without chunking or
  // artificial delays, preventing layout jitter and mimicking a true liquid stream.

  const STREAM_CHARS_PER_SEC = 90; // ~1.5 chars per frame at 60fps
  const STREAM_MIN_RENDER_MS = 16; // ~60fps React renders

  const streamRafRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (streamRafRef.current) {
        cancelAnimationFrame(streamRafRef.current);
      }
    };
  }, []);

  function startStreamingMessage(
    sessionId: string,
    messageId: string,
    payload: Omit<UIMessage, "id" | "role" | "content"> & { content: string },
  ) {
    // Cancel any existing animation
    if (streamRafRef.current) {
      cancelAnimationFrame(streamRafRef.current);
      streamRafRef.current = null;
    }

    const fullText = payload.content;
    let cursor = 0;
    let lastRenderTime = 0;

    // Initial state: empty content, streaming status
    updateSession(sessionId, (session) => ({
      ...session,
      updatedAt: new Date().toISOString(),
      messages: session.messages.map((message) =>
        message.id === messageId
          ? {
            ...message,
            content: "",
            citations: payload.citations,
            safety: payload.safety,
            retrievalMeta: payload.retrievalMeta,
            graph: payload.graph,
            tts: payload.tts,
            status: "streaming",
            feedback: null,
          }
          : message,
      ),
    }));

    function tick(timestamp: number) {
      // Calculate time-based character budget
      const elapsed = lastRenderTime === 0 ? 16 : timestamp - lastRenderTime;
      const charBudget = Math.max(1, Math.round((STREAM_CHARS_PER_SEC * elapsed) / 1000));

      // Advance cursor
      cursor = Math.min(fullText.length, cursor + charBudget);
      const done = cursor >= fullText.length;

      // Throttle React renders to ~60fps
      if (timestamp - lastRenderTime >= STREAM_MIN_RENDER_MS || done) {
        lastRenderTime = timestamp;

        updateSession(sessionId, (session) => ({
          ...session,
          updatedAt: new Date().toISOString(),
          messages: session.messages.map((message) =>
            message.id === messageId
              ? {
                ...message,
                content: fullText.slice(0, cursor),
                citations: payload.citations,
                safety: payload.safety,
                retrievalMeta: payload.retrievalMeta,
                graph: payload.graph,
                tts: payload.tts,
                status: done ? "ready" : "streaming",
                feedback: message.feedback ?? null,
              }
              : message,
          ),
        }));
      }

      if (done) {
        streamRafRef.current = null;
        setLoading(false);
      } else {
        streamRafRef.current = requestAnimationFrame(tick);
      }
    }

    // Kick off the rAF loop
    streamRafRef.current = requestAnimationFrame(tick);
  }

  async function handleSend(payload: { question: string; attachment?: ChatAttachment }) {
    if (!currentSession) return;

    const question = payload.question.trim();
    if (!question && !payload.attachment) return;

    setLoading(true);
    setAutoScrollEnabled(true);

    const userMessage: UIMessage = {
      id: makeId(),
      role: "user",
      content: question || DEFAULT_IMAGE_PROMPT,
      attachment: payload.attachment,
      feedback: null,
    };

    const assistantPlaceholderId = makeId();
    const isFirstQuestion = !currentSession.messages.some((message) => message.role === "user");
    const nextTitle = isFirstQuestion
      ? summarizeSessionTitle(question || DEFAULT_IMAGE_PROMPT)
      : currentSession.title;

    updateSession(currentSession.id, (session) => ({
      ...session,
      title: nextTitle,
      updatedAt: new Date().toISOString(),
      messages: [
        ...session.messages,
        userMessage,
        {
          id: assistantPlaceholderId,
          role: "assistant",
          content: "",
          status: "thinking",
          feedback: null,
        },
      ],
    }));
    requestAnimationFrame(() => scrollToBottom(false));

    const voiceInstruct = ttsSettings ? buildVoiceInstruct(ttsSettings) : undefined;

    try {
      if (payload.attachment?.dataUrl) {
        const result = await sendVisionTest({
          prompt: question || DEFAULT_IMAGE_PROMPT,
          imageDataUrl: payload.attachment.dataUrl,
        });

        startStreamingMessage(currentSession.id, assistantPlaceholderId, {
          content: result.answer,
          citations: [],
          safety: undefined,
          retrievalMeta: { model: result.model, mode: "vision" },
          graph: undefined,
          tts: undefined,
        });
        return;
      }

      const data = await sendChat({
        question,
        sessionId: currentSession.id,
        identityId: buildIdentityId(currentUser, currentSession.id),
        top_k: 5,
        language: "vi",
        ttsEnabled: ttsActive,
        ttsVoiceInstruct: voiceInstruct,
      });

      startStreamingMessage(currentSession.id, assistantPlaceholderId, {
        content: data.answer,
        citations: data.citations,
        safety: data.safety,
        retrievalMeta: data.retrieval_meta,
        graph: data.graph,
        tts: data.tts,
      });
    } catch (err: any) {
      updateSession(currentSession.id, (session) => ({
        ...session,
        updatedAt: new Date().toISOString(),
        messages: session.messages.map((message) =>
          message.id === assistantPlaceholderId
            ? {
              ...message,
              content: `Lỗi gọi API: ${err.message ?? "Không rõ lỗi"}`,
              status: "ready",
            }
            : message,
        ),
      }));
      setLoading(false);
    }
  }

  function handleToggleDarkMode() {
    const next = !darkMode;
    setDarkMode(next);
    if (next) {
      document.documentElement.classList.add("dark");
      document.documentElement.classList.remove("light");
      document.documentElement.style.setProperty("--input-fade-from", "#131314");
      document.documentElement.style.setProperty("--input-fade-via", "rgba(19,19,20,0.8)");
    } else {
      document.documentElement.classList.remove("dark");
      document.documentElement.classList.add("light");
      document.documentElement.style.setProperty("--input-fade-from", "#f7fafe");
      document.documentElement.style.setProperty("--input-fade-via", "rgba(247,250,254,0.8)");
    }
  }

  return (
    <>
      {/* ── Fixed Hamburger Button — always anchored top-left ── */}
      <button
        type="button"
        className="fixed top-3 left-3 z-[60] text-[#444652] dark:text-[#c5c5d4] p-2 hover:bg-[#e0e3e7] dark:hover:bg-[rgba(184,196,255,0.12)] rounded-full transition-colors flex items-center justify-center"
        onClick={() => setSidebarOpen(!sidebarOpen)}
      >
        <span className="material-symbols-outlined text-[1.4rem]">menu</span>
      </button>

      {/* ── Mobile overlay ── */}
      {sidebarOpen && (
        <div className="fixed inset-0 bg-[#181c1f]/20 z-30 lg:hidden" onClick={() => setSidebarOpen(false)} />
      )}

      {/* ── Sidebar — full 100vh, background runs top-to-bottom ── */}
      <aside className={`h-screen w-72 flex flex-col fixed left-0 top-0 p-4 pt-14 space-y-4 bg-[#f1f4f8] dark:bg-[#1b1b1f] z-40 border-r border-transparent transition-all duration-300 ease-in-out ${sidebarOpen ? "translate-x-0" : "-translate-x-full"}`}>
        <button
          className="w-full flex items-center justify-center gap-2 bg-gradient-to-r from-primary to-primary-container text-on-primary py-3 px-4 rounded-xl font-medium shadow-[0_8px_32px_rgba(24,28,31,0.06)] hover:opacity-90 transition-opacity active:scale-95"
          onClick={handleCreateSession}
          disabled={loading}
        >
          <span className="material-symbols-outlined">add</span>
          New Consultation
        </button>

        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl text-sm font-semibold transition-all active:scale-95 ${
              activeView === "chat"
                ? "bg-white dark:bg-[#2d3135] text-[#00278d] dark:text-white shadow-sm"
                : "text-[#444652] dark:text-[#c5c5d4] hover:bg-white/80 dark:hover:bg-[#2d3135]"
            }`}
            onClick={() => setActiveView("chat")}
          >
            <span className="material-symbols-outlined text-[18px]">forum</span>
            Chat
          </button>
          <button
            type="button"
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl text-sm font-semibold transition-all active:scale-95 ${
              activeView === "tts-test"
                ? "bg-white dark:bg-[#2d3135] text-[#00278d] dark:text-white shadow-sm"
                : "text-[#444652] dark:text-[#c5c5d4] hover:bg-white/80 dark:hover:bg-[#2d3135]"
            }`}
            onClick={() => {
              setActiveView("tts-test");
              if (typeof window !== "undefined" && window.innerWidth < 960) {
                setSidebarOpen(false);
              }
            }}
          >
            <span className="material-symbols-outlined text-[18px]">record_voice_over</span>
            T2S
          </button>
        </div>

        <div className="flex-1 overflow-y-auto space-y-2 mt-6 no-scrollbar">
          {groupedSessions.map(([label, items]) => (
            <div key={label} className="mb-4">
              <h3 className="text-xs font-semibold text-[#444652] uppercase tracking-wider mb-3 px-2">{label}</h3>
              {items.map((session) => (
                <div key={session.id} className={`flex items-center justify-between p-3 rounded-xl transition-all active:scale-95 font-medium text-sm cursor-pointer group ${session.id === currentSession?.id ? 'bg-[#ffffff] dark:bg-[#2d3135] text-[#00278d] dark:text-[#ffffff] shadow-sm' : 'text-[#444652] dark:text-[#c5c5d4] hover:bg-[#ffffff]/80 dark:hover:bg-[#2d3135]'}`} onClick={() => handleSelectSession(session.id)}>
                  <div className="flex items-center gap-3 overflow-hidden">
                    <span className="material-symbols-outlined shrink-0 text-[20px]" style={{ fontVariationSettings: session.id === currentSession?.id ? "'FILL' 1" : "'FILL' 0" }}>history</span>
                    <span className="truncate">{session.title}</span>
                  </div>
                  <button type="button" className="opacity-0 group-hover:opacity-100 p-1.5 hover:bg-red-100 text-red-500 rounded-full transition-all flex items-center justify-center shrink-0" onClick={(e) => { e.stopPropagation(); void handleDeleteSession(session.id); }}>
                    <span className="material-symbols-outlined text-[16px]">delete</span>
                  </button>
                </div>
              ))}
            </div>
          ))}
        </div>
        <div className="pt-4 space-y-1 border-t border-outline-variant/20">
          {/* Settings with Dark Mode Toggle */}
          <div className="flex items-center justify-between p-3 text-[#444652] dark:text-[#c5c5d4] hover:bg-[#ffffff]/80 dark:hover:bg-[rgba(184,196,255,0.12)] rounded-xl transition-all text-sm font-medium cursor-pointer" onClick={handleToggleDarkMode}>
            <div className="flex items-center gap-3">
              <span className="material-symbols-outlined">{darkMode ? 'dark_mode' : 'light_mode'}</span>
              <span>{darkMode ? 'Dark Mode' : 'Light Mode'}</span>
            </div>
            <div className={`theme-toggle ${darkMode ? 'active' : ''}`}>
              <div className="toggle-knob" />
            </div>
          </div>
          <button type="button" className="w-full flex items-center gap-3 p-3 text-[#444652] dark:text-[#c5c5d4] hover:bg-[#ffffff]/80 dark:hover:bg-[rgba(184,196,255,0.12)] rounded-xl transition-all text-sm font-medium text-left" onClick={() => setHelpOpen(true)}>
            <span className="material-symbols-outlined">help</span>
            Help Center
          </button>
        </div>
      </aside>

      {/* ── Main Chat Area — header is INSIDE here ── */}
      <main className={`h-screen flex flex-col relative w-full transition-all duration-300 ease-in-out ${sidebarOpen ? 'lg:pl-72' : 'lg:pl-0'}`}>
        {/* Header — responsive: syncs padding with sidebar transition */}
        <header className={`shrink-0 h-14 flex items-center justify-between pr-4 lg:pr-6 bg-[#f7fafe] dark:bg-[#131314] pl-[4.5rem] transition-all duration-300 ease-in-out`}>
          {/* Left: A* Care text wordmark */}
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-[1.25rem] font-semibold text-[#1a1a1d] dark:text-[#e3e3e3] tracking-tight select-none">A* Care</span>
          </div>

          {/* Center: session title — auto-centers in available header space */}
          <div className="absolute inset-x-0 top-0 h-14 flex items-center justify-center pointer-events-none">
            <div className={`max-w-[50%] transition-all duration-300 ease-in-out hidden sm:block ${sidebarOpen ? 'lg:pl-72' : 'lg:pl-0'}`}>
              {activeView === "tts-test" ? (
                <h2 className="text-[1.25rem] font-bold text-[#1a1a1d] dark:text-white tracking-tight truncate">
                  T2S Test
                </h2>
              ) : currentSession && currentSession.title !== DEFAULT_SESSION_TITLE && currentMessages.length > 0 ? (
                <h2 className="text-[1.25rem] font-bold text-[#1a1a1d] dark:text-white tracking-tight truncate">{currentSession.title}</h2>
              ) : null}
            </div>
          </div>

          {/* Right: avatar */}
          <div className="flex items-center shrink-0 relative z-20" ref={userMenuRef}>
            <button
              type="button"
              className="chat-user-trigger"
              onClick={() => setUserMenuOpen((prev) => !prev)}
            >
              <div className="chat-user-meta hidden sm:flex">
                <span className="chat-user-name">{currentUser.fullName}</span>
                <span className="chat-user-role">{currentUser.roleLabel}</span>
              </div>
              <div className="chat-user-avatar">
                {currentUser.avatarLetter}
              </div>
            </button>

            {userMenuOpen ? (
              <div className="chat-user-menu">
                <div className="chat-user-menu-item chat-user-menu-greeting">
                  <span className="chat-user-menu-title">Xin chào {currentUser.fullName}</span>
                  <span className="chat-user-menu-subtitle">{currentUser.roleLabel}</span>
                </div>

                {currentUser.role === "ADMIN" ? (
                  <>
                    <button
                      type="button"
                      className="chat-user-menu-item"
                      onClick={handleOpenGrafana}
                    >
                      Quản lý tài nguyên
                    </button>
                    <button
                      type="button"
                      className="chat-user-menu-item"
                      onClick={handleExportDpoFeedbackCsv}
                    >
                      Xuất phản hồi DPO
                    </button>
                    <button
                      type="button"
                      className="chat-user-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setAuditOpen(true);
                      }}
                    >
                      Xem audit chi tiết
                    </button>
                  </>
                ) : null}

                {currentUser.isLoggedIn ? (
                  <button
                    type="button"
                    className="chat-user-menu-item chat-user-menu-danger"
                    onClick={() => void handleLogout()}
                  >
                    Đăng xuất
                  </button>
                ) : (
                  <div className="chat-user-menu-item chat-user-menu-muted">
                    Đăng nhập ở hệ thống A* Care để đồng bộ phiên và vai trò.
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </header>

        {activeView === "tts-test" ? (
          <div className="flex-1 overflow-y-auto px-6 md:px-12 py-8 w-full no-scrollbar">
            <TTSTester config={ttsConfig} settings={ttsSettings} />
          </div>
        ) : (
        <>
        {/* Chat messages scroll area */}
        <div className="flex-1 overflow-y-auto px-6 md:px-12 py-8 pb-36 space-y-8 w-full mx-auto max-w-4xl lg:px-16 no-scrollbar" ref={scrollViewportRef} onScroll={handleScroll}>
          {!currentMessages.length ? (
            <div className="flex flex-col items-center justify-center pt-10 pb-6 text-center space-y-4" key={currentSession?.id}>
              <img alt="A* Care" className="h-16 w-16 object-contain opacity-80 rounded-2xl shadow-sm animate-float-up" src={iconImage} />
              <h1 className="text-[2.75rem] font-bold text-on-surface dark:text-[#e0e3e7] tracking-tight leading-tight animate-float-up-delay-1">Clinic AI sẵn sàng hỗ trợ bạn.</h1>
              <p className="text-on-surface-variant dark:text-[#9ca3af] text-base max-w-lg animate-float-up-delay-2">Hỏi về tài liệu, xét nghiệm, thuốc, triệu chứng hoặc đính kèm ảnh để phân tích nhanh trong cùng một khung chat.</p>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-8 max-w-3xl animate-float-up-delay-3">
                {SUGGESTED_QUESTIONS.map((question) => (
                  <button key={question} type="button" className="flex items-start text-left gap-3 p-4 bg-surface-container-highest/20 hover:bg-surface-container-highest/40 dark:bg-[#2d3134]/60 dark:hover:bg-[#2d3134] rounded-xl transition-colors border border-outline-variant/30 dark:border-[#444652]/40 active:scale-95" onClick={() => void handleSend({ question })} disabled={loading}>
                    <span className="material-symbols-outlined text-[#00278d] dark:text-[#b8c4ff] flex-shrink-0 mt-0.5" style={{ fontVariationSettings: "'FILL' 1" }}>lightbulb</span>
                    <span className="text-sm font-medium text-on-surface dark:text-[#e0e3e7] leading-relaxed">{question}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            currentMessages.map((message) => (
              <MessageBubble
                key={message.id}
                message={message}
                ttsEnabled={ttsActive}
                ttsLanguage={ttsConfig?.language ?? "vi"}
                ttsSettings={ttsSettings ?? undefined}
                onFeedback={handleFeedback}
              />
            ))
          )}
        </div>

        {!autoScrollEnabled && currentMessages.length ? (
          <div className="absolute bottom-[140px] left-1/2 -translate-x-1/2 z-20">
            <button type="button" className="flex items-center gap-2 px-4 py-2 bg-surface-container-low dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] rounded-full shadow-md text-sm font-medium hover:bg-surface-container-high dark:hover:bg-[#444652] transition-colors" onClick={() => scrollToBottom()}>
              <span className="material-symbols-outlined text-lg">south</span>
              Mới nhất
            </button>
          </div>
        ) : null}

        {/* Input bar — fixed to bottom, responsive to sidebar like the header */}
        <div className={`fixed bottom-0 left-0 right-0 pointer-events-none h-40 flex items-end justify-center pb-5 z-10 transition-all duration-300 ease-in-out ${sidebarOpen ? 'lg:pl-72' : 'lg:pl-0'}`} style={{ background: 'linear-gradient(to top, var(--input-fade-from, #f7fafe) 0%, var(--input-fade-via, rgba(247,250,254,0.8)) 60%, transparent 100%)' }}>
          <div className="w-full max-w-3xl mx-auto pointer-events-auto px-6">
            <ChatInput
              onSend={handleSend}
              disabled={loading}
              asrAvailable={Boolean(asrConfig?.enabled)}
              ttsAvailable={ttsAvailable}
              ttsEnabled={ttsActive}
              onToggleTts={setTTSUserEnabled}
              onOpenSettings={() => setSettingsOpen(true)}
            />
            <div className="text-center mt-3 text-[0.75rem] text-on-surface-variant dark:text-[#9ca3af] font-medium">
              A* Care có thể chưa chính xác 100%. Hãy kiểm tra lại với bác sĩ.
            </div>
          </div>
        </div>
        </>
        )}
      </main>

      {settingsOpen && ttsSettings ? (
        <div className="fixed inset-0 bg-[#181c1f]/40 z-[100] flex items-center justify-center p-4 backdrop-blur-sm" onClick={() => setSettingsOpen(false)}>
          <div className="bg-surface dark:bg-[#1f2123] rounded-3xl w-full max-w-md shadow-2xl overflow-hidden border border-outline-variant/20 dark:border-[#444652]/30" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b border-outline-variant/30 dark:border-[#444652]/30 flex justify-between items-start">
              <div>
                <h2 className="text-xl font-bold text-on-surface dark:text-[#e0e3e7]">Cài đặt giọng đọc</h2>
                <p className="text-sm text-on-surface-variant dark:text-[#9ca3af] mt-1">Điều chỉnh cấu hình Text-to-Speech</p>
              </div>
              <button className="p-2 rounded-full hover:bg-surface-container dark:hover:bg-[#2d3134] active:scale-95 transition-all flex items-center justify-center text-on-surface dark:text-[#e0e3e7]" onClick={() => setSettingsOpen(false)}>
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div className="p-6 max-h-[80vh] overflow-y-auto no-scrollbar">
              <TTSSettingsPanel
                config={ttsConfig}
                available={ttsAvailable}
                enabled={ttsActive}
                onToggleEnabled={setTTSUserEnabled}
                settings={ttsSettings}
                onChange={setTTSSettings}
              />
            </div>
          </div>
        </div>
      ) : null}

      {auditOpen && currentUser.role === "ADMIN" ? (
        <div
          className="fixed inset-0 bg-[#181c1f]/45 z-[110] flex items-center justify-center p-4 backdrop-blur-sm"
          onClick={() => setAuditOpen(false)}
        >
          <div
            className="bg-surface dark:bg-[#1f2123] rounded-3xl w-full max-w-6xl max-h-[88vh] shadow-2xl overflow-hidden border border-outline-variant/20 dark:border-[#444652]/30 flex flex-col"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="p-5 border-b border-outline-variant/30 dark:border-[#444652]/30 flex items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-bold text-on-surface dark:text-[#e0e3e7]">Audit chat</h2>
                <p className="text-sm text-on-surface-variant dark:text-[#9ca3af] mt-1">
                  Xem lượt đánh giá sao và xuất toàn bộ log audit ra CSV.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  className="px-4 py-2 rounded-full bg-[#00278d] text-white text-sm font-semibold hover:opacity-90 transition-opacity disabled:opacity-60"
                  onClick={() => void handleExportAuditCsv()}
                  disabled={exportingAudit}
                >
                  {exportingAudit ? "Đang xuất..." : "Xuất CSV"}
                </button>
                <button
                  type="button"
                  className="p-2 rounded-full hover:bg-surface-container dark:hover:bg-[#2d3134] transition-colors text-on-surface dark:text-[#e0e3e7]"
                  onClick={() => setAuditOpen(false)}
                >
                  <span className="material-symbols-outlined">close</span>
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto no-scrollbar p-5">
              <AuditPanel />
            </div>
          </div>
        </div>
      ) : null}

      {/* Help Center Modal */}
      {helpOpen && (
        <div className="fixed inset-0 bg-[#181c1f]/40 z-[100] flex items-center justify-center p-4 backdrop-blur-sm" onClick={() => setHelpOpen(false)}>
          <div className="bg-surface dark:bg-[#1f2123] rounded-3xl w-full max-w-sm shadow-2xl overflow-hidden border border-outline-variant/20 dark:border-[#444652]/30" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b border-outline-variant/30 dark:border-[#444652]/30 flex justify-between items-center">
              <h2 className="text-lg font-bold text-on-surface dark:text-[#e0e3e7] flex items-center gap-2">
                <span className="material-symbols-outlined text-primary dark:text-[#b8c4ff]">info</span>
                Help Center
              </h2>
              <button className="p-2 rounded-full hover:bg-surface-container dark:hover:bg-[#2d3134] active:scale-95 transition-all flex items-center justify-center text-on-surface dark:text-[#e0e3e7]" onClick={() => setHelpOpen(false)}>
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div className="p-6 text-center space-y-3">
              <img alt="A* Care" className="h-14 w-auto mx-auto object-contain rounded-xl" src={fullLogo} />
              <p className="text-on-surface dark:text-[#e0e3e7] text-base font-medium leading-relaxed">
                Trợ lý chatbot của A* Care
              </p>
              <p className="text-on-surface-variant dark:text-[#9ca3af] text-sm">
                Develop by <span className="font-bold text-on-surface dark:text-[#e0e3e7]">Nguyễn Tuấn Anh</span> — A* Squad Member
              </p>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

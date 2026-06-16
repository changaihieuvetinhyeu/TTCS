import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import * as PIXI from "pixi.js";

import {
  fetchASRConfig,
  sendVTuberMedicalAssistant,
  sendVTuberSpeak,
  transcribeAudio,
} from "../lib/api";
import type {
  AvatarTimeline,
  AvatarTimelineFrame,
  ChatCitation,
  VTuberAssistantResponse,
} from "../lib/types";

type ThreadMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: ChatCitation[];
  emergencyNotice?: string | null;
  safetyLabel?: string;
};

type Live2DModelConstructor = {
  from(url: string, options?: Record<string, unknown>): Promise<MutableLive2DModel>;
  registerTicker?: (ticker: typeof PIXI.Ticker) => void;
};

type MutableLive2DModel = PIXI.DisplayObject & {
  anchor?: { set: (x: number, y: number) => void };
  autoUpdate?: boolean;
  destroyed?: boolean;
  height: number;
  width: number;
  internalModel?: {
    coreModel?: {
      _model?: {
        getRenderOrders?: () => ArrayLike<number>;
        drawables?: {
          count?: number;
          renderOrders?: ArrayLike<number>;
        };
      };
      getDrawableCount?: () => number;
      getDrawableRenderOrders?: () => ArrayLike<number> | undefined;
      setParameterValueById?: (id: string, value: number) => void;
    };
    renderer?: {
      _sortedDrawableIndexList?: number[];
      _clippingManager?: {
        _clippingContextListForDraw?: unknown[];
        _clippingContextListForMask?: unknown[];
        getClippingContextListForDraw?: () => unknown[] | undefined;
      };
    };
  };
  _render?: (renderer: PIXI.Renderer) => void;
  destroy?: (options?: unknown) => void;
};

const DEFAULT_DISCLAIMER =
  "Trợ lý này chỉ hỗ trợ thông tin và hướng dẫn hành chính cho phòng khám, không thay thế bác sĩ, không chẩn đoán và không kê đơn.";
const STABLE_TTS_VOICE_INSTRUCT = "female, young adult, moderate pitch";
const CUSTOM_TTS_SPEAKER_OPTIONS = [
  {
    id: "fixed_female",
    label: "Fixed Female",
    instruct: STABLE_TTS_VOICE_INSTRUCT,
  },
  {
    id: "female_soft",
    label: "Female Soft",
    instruct: "female, middle-aged, moderate pitch",
  },
  {
    id: "male_calm",
    label: "Male Calm",
    instruct: "male, young adult, low pitch",
  },
  {
    id: "male_warm",
    label: "Male Warm",
    instruct: "male, middle-aged, moderate pitch",
  },
  {
    id: "senior_female",
    label: "Senior Female",
    instruct: "female, elderly, low pitch",
  },
  {
    id: "whisper",
    label: "Whisper",
    instruct: "female, young adult, whisper",
  },
] as const;
const DEFAULT_LIVE2D_MODEL_URL =
  import.meta.env.VITE_LIVE2D_MODEL_URL?.trim() ||
  "/live2d/tuzi_mian/tuzi%20mian.model3.json";
const DEFAULT_LIVE2D_CORE_URL =
  import.meta.env.VITE_LIVE2D_CORE_URL?.trim() ||
  "/live2d/core/live2dcubismcore.min.js";

const DEFAULT_CLINIC_INFO = {
  name: "A Star Care Clinic",
  role: "Virtual clinic receptionist and medical support assistant",
  appointment_hint:
    "Bạn có thể hỏi về đặt lịch, chuẩn bị trước khi khám hoặc thông tin dịch vụ.",
  safety_scope: [
    "Không chẩn đoán.",
    "Không kê đơn hoặc đưa liều thuốc.",
    "Khuyến nghị đi khám khi có triệu chứng đáng lo.",
    "Hướng dẫn cấp cứu ngay khi phát hiện dấu hiệu nguy hiểm.",
  ],
};

let cubismCorePromise: Promise<void> | undefined;
let live2DModelConstructor: Live2DModelConstructor | undefined;
const live2DBaseSize = new WeakMap<MutableLive2DModel, { width: number; height: number }>();

function makeId(prefix: string) {
  if ("randomUUID" in crypto) {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function createSessionId() {
  const stored = localStorage.getItem("clinic-vtuber-session-id");
  if (stored) return stored;
  const next = makeId("session");
  localStorage.setItem("clinic-vtuber-session-id", next);
  return next;
}

function base64ToBlob(base64: string, contentType = "audio/wav") {
  const binary = atob(base64);
  const chunks = [];
  for (let offset = 0; offset < binary.length; offset += 8192) {
    const slice = binary.slice(offset, offset + 8192);
    const bytes = new Uint8Array(slice.length);
    for (let index = 0; index < slice.length; index += 1) {
      bytes[index] = slice.charCodeAt(index);
    }
    chunks.push(bytes);
  }
  return new Blob(chunks, { type: contentType });
}

function safetyLabel(response: VTuberAssistantResponse) {
  if (response.safety?.red_flag) return "Emergency guidance";
  if (response.safety?.requires_handoff) return "Clinician handoff";
  return "Clinic support";
}

function frameForTime(frames: AvatarTimelineFrame[], timeMs: number) {
  if (!frames.length) return null;
  let low = 0;
  let high = frames.length - 1;
  while (low <= high) {
    const middle = Math.floor((low + high) / 2);
    if (frames[middle].time_ms <= timeMs) {
      low = middle + 1;
    } else {
      high = middle - 1;
    }
  }
  return frames[Math.max(0, high)];
}

async function ensureCubismCore() {
  const windowWithCore = window as Window & { Live2DCubismCore?: unknown };
  if (windowWithCore.Live2DCubismCore) return;
  cubismCorePromise ??= loadScript(DEFAULT_LIVE2D_CORE_URL).catch((error) => {
    cubismCorePromise = undefined;
    throw error;
  });
  await cubismCorePromise;
  if (!windowWithCore.Live2DCubismCore) {
    throw new Error("Live2D Cubism Core did not initialize.");
  }
}

function loadScript(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded === "true") {
        resolve();
        return;
      }
      existing.addEventListener("load", () => resolve(), { once: true });
      existing.addEventListener("error", () => reject(new Error(`Could not load ${src}`)), {
        once: true,
      });
      return;
    }

    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.onload = () => {
      script.dataset.loaded = "true";
      resolve();
    };
    script.onerror = () => reject(new Error(`Could not load ${src}`));
    document.head.appendChild(script);
  });
}

async function loadLive2DModelConstructor() {
  await ensureCubismCore();
  if (!live2DModelConstructor) {
    const module = (await import("pixi-live2d-display/cubism4")) as {
      Live2DModel: Live2DModelConstructor;
    };
    live2DModelConstructor = module.Live2DModel;
    live2DModelConstructor.registerTicker?.(PIXI.Ticker);
  }
  return live2DModelConstructor;
}

function installLive2DRenderGuard(
  model: MutableLive2DModel,
  onFailure: (error: unknown) => void,
) {
  installCubism5Compatibility(model);
  stabilizeLive2DRenderer(model);
  const originalRender = model._render?.bind(model);
  if (!originalRender) return;

  let failed = false;
  model._render = (renderer: PIXI.Renderer) => {
    if (failed || model.destroyed) return;
    try {
      const renderOrders = model.internalModel?.coreModel?.getDrawableRenderOrders?.();
      if (!renderOrders) {
        throw new Error("Live2D drawable render order is unavailable.");
      }
      stabilizeLive2DRenderer(model);
      originalRender(renderer);
    } catch (error) {
      failed = true;
      model.renderable = false;
      onFailure(error);
    }
  };
}

function installCubism5Compatibility(model: MutableLive2DModel) {
  const coreModel = model.internalModel?.coreModel;
  const rawModel = coreModel?._model;
  const getRenderOrders = rawModel?.getRenderOrders?.bind(rawModel);
  if (!coreModel || !rawModel || !getRenderOrders) return;

  coreModel.getDrawableRenderOrders = () =>
    rawModel.drawables?.renderOrders ?? getRenderOrders();

  if (rawModel.drawables && !rawModel.drawables.renderOrders) {
    Object.defineProperty(rawModel.drawables, "renderOrders", {
      configurable: true,
      get: getRenderOrders,
    });
  }
}

function stabilizeLive2DRenderer(model: MutableLive2DModel) {
  const coreModel = model.internalModel?.coreModel;
  const renderer = model.internalModel?.renderer;
  const drawableCount = Number(
    coreModel?.getDrawableCount?.() ?? coreModel?._model?.drawables?.count ?? 0,
  );
  if (!renderer || drawableCount <= 0) return;

  if (!Array.isArray(renderer._sortedDrawableIndexList)) {
    renderer._sortedDrawableIndexList = [];
  }
  while (renderer._sortedDrawableIndexList.length < drawableCount) {
    renderer._sortedDrawableIndexList.push(0);
  }

  const clippingManager = renderer._clippingManager;
  if (!clippingManager) return;
  if (!Array.isArray(clippingManager._clippingContextListForMask)) {
    clippingManager._clippingContextListForMask = [];
  }
  const ensureDrawList = () => {
    if (!Array.isArray(clippingManager._clippingContextListForDraw)) {
      clippingManager._clippingContextListForDraw = [];
    }
    while (clippingManager._clippingContextListForDraw.length < drawableCount) {
      clippingManager._clippingContextListForDraw.push(null);
    }
    return clippingManager._clippingContextListForDraw;
  };
  ensureDrawList();
  clippingManager.getClippingContextListForDraw = ensureDrawList;
}

function fitLive2DModel(app: PIXI.Application, model: MutableLive2DModel) {
  let baseSize = live2DBaseSize.get(model);
  if (!baseSize) {
    const scale = model.scale as PIXI.ObservablePoint | undefined;
    const scaleX = scale?.x || 1;
    const scaleY = scale?.y || 1;
    baseSize = {
      width: Math.max(model.width / scaleX, 1),
      height: Math.max(model.height / scaleY, 1),
    };
    live2DBaseSize.set(model, baseSize);
  }

  model.x = app.renderer.width / 2;
  model.y = app.renderer.height * 0.66;
  const scale = Math.min(
    (app.renderer.width / baseSize.width) * 1.18,
    (app.renderer.height / baseSize.height) * 1.34,
  );
  model.scale?.set?.(scale);
}

function formatError(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export default function VTuberClinicPage() {
  const sessionId = useMemo(createSessionId, []);
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ThreadMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "Xin chào, mình là trợ lý ảo của phòng khám. Mình có thể hỗ trợ thông tin chung, đặt lịch và hướng dẫn bạn khi cần gặp nhân viên y tế.",
      safetyLabel: "Clinic support",
    },
  ]);
  const [latestResponse, setLatestResponse] =
    useState<VTuberAssistantResponse | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [audioSource, setAudioSource] = useState("");
  const [audioContentType, setAudioContentType] = useState("audio/wav");
  const [playbackBlocked, setPlaybackBlocked] = useState(false);
  const [mouthOpen, setMouthOpen] = useState(0.06);
  const [expression, setExpression] = useState("neutral");
  const [live2dState, setLive2DState] = useState<"loading" | "ready" | "fallback">(
    "loading",
  );
  const [live2dMessage, setLive2DMessage] = useState("Loading Tuzi Mian...");
  const [asrEnabled, setAsrEnabled] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [asrMessage, setAsrMessage] = useState("");
  const [customSpeechText, setCustomSpeechText] = useState("");
  const [customSpeechSpeaker, setCustomSpeechSpeaker] = useState<string>(
    CUSTOM_TTS_SPEAKER_OPTIONS[0].id,
  );
  const [isCustomSpeaking, setIsCustomSpeaking] = useState(false);
  const [customSpeechMessage, setCustomSpeechMessage] = useState("");

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const threadRef = useRef<HTMLDivElement | null>(null);
  const live2dHostRef = useRef<HTMLDivElement | null>(null);
  const pixiAppRef = useRef<PIXI.Application | null>(null);
  const live2dModelRef = useRef<MutableLive2DModel | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const recordedChunksRef = useRef<BlobPart[]>([]);
  const audioUrlRef = useRef("");
  const animationFrameRef = useRef<number | null>(null);
  const timelineRef = useRef<AvatarTimeline | null>(null);
  const silentTimelineStartedAtRef = useRef(0);

  const clinicInfo = latestResponse?.clinic_info ?? DEFAULT_CLINIC_INFO;
  const disclaimer = latestResponse?.disclaimer ?? DEFAULT_DISCLAIMER;
  const lastAssistant = [...messages].reverse().find((item) => item.role === "assistant");

  function stopTimeline() {
    if (animationFrameRef.current !== null) {
      cancelAnimationFrame(animationFrameRef.current);
      animationFrameRef.current = null;
    }
  }

  function setLive2DParameter(id: string, value: number) {
    const coreModel = live2dModelRef.current?.internalModel?.coreModel;
    coreModel?.setParameterValueById?.(id, value);
  }

  function applyAvatarFrame(nextMouthOpen: number, nextExpression = "neutral", timeMs = 0) {
    const clampedMouth = Math.max(0, Math.min(1, nextMouthOpen));
    setMouthOpen(clampedMouth);
    setExpression(nextExpression);

    setLive2DParameter("ParamMouthOpenY", clampedMouth);
    setLive2DParameter("ParamMouthForm", 0.2 + clampedMouth * 0.25);
    setLive2DParameter("ParamCheek", nextExpression === "talking" ? 0.25 : 0.08);
    setLive2DParameter("ParamAngleX", Math.sin(timeMs / 900) * 5);
    setLive2DParameter("ParamAngleY", Math.sin(timeMs / 1200) * 3);
    setLive2DParameter("ParamBodyAngleX", Math.sin(timeMs / 1100) * 2);
  }

  function resetAvatarFrame() {
    applyAvatarFrame(0.06, "neutral", 0);
  }

  function animateTimeline(audioControlled: boolean) {
    stopTimeline();
    const timeline = timelineRef.current;
    if (!timeline?.frames.length) {
      resetAvatarFrame();
      return;
    }

    if (!audioControlled) {
      silentTimelineStartedAtRef.current = performance.now();
    }

    const tick = () => {
      const audio = audioRef.current;
      const timeMs = audioControlled
        ? Math.round((audio?.currentTime ?? 0) * 1000)
        : Math.round(performance.now() - silentTimelineStartedAtRef.current);
      const frame = frameForTime(timeline.frames, timeMs);
      applyAvatarFrame(frame?.mouth_open ?? 0.06, frame?.expression ?? "neutral", timeMs);

      const shouldContinue = audioControlled
        ? Boolean(audio && !audio.paused && !audio.ended)
        : timeMs < timeline.duration_ms;
      if (shouldContinue) {
        animationFrameRef.current = requestAnimationFrame(tick);
      } else {
        resetAvatarFrame();
        animationFrameRef.current = null;
      }
    };

    animationFrameRef.current = requestAnimationFrame(tick);
  }

  function replaceAudioSource(nextSource: string, contentType = "audio/wav") {
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
    }
    audioUrlRef.current = nextSource;
    setAudioSource(nextSource);
    setAudioContentType(contentType);
  }

  useEffect(() => {
    return () => {
      stopTimeline();
      if (mediaRecorderRef.current?.state === "recording") {
        mediaRecorderRef.current.stop();
      }
      mediaStreamRef.current?.getTracks().forEach((track) => track.stop());
      if (audioUrlRef.current) {
        URL.revokeObjectURL(audioUrlRef.current);
      }
    };
  }, []);

  useLayoutEffect(() => {
    const thread = threadRef.current;
    if (!thread) return;

    const scrollToLatest = () => {
      thread.scrollTo({
        top: thread.scrollHeight,
        behavior: "smooth",
      });
    };

    scrollToLatest();
    const frame = window.requestAnimationFrame(scrollToLatest);
    const timeout = window.setTimeout(scrollToLatest, 80);

    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(timeout);
    };
  }, [messages.length, isSending]);

  useEffect(() => {
    let cancelled = false;
    fetchASRConfig()
      .then((config) => {
        if (!cancelled) {
          setAsrEnabled(Boolean(config.enabled && config.supports_recording_upload));
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setAsrEnabled(false);
          setAsrMessage(formatError(error));
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    let resizeHandler: (() => void) | undefined;

    async function setupLive2D() {
      const host = live2dHostRef.current;
      if (!host) return;

      setLive2DState("loading");
      setLive2DMessage("Loading Tuzi Mian...");

      const app = new PIXI.Application({
        resizeTo: host,
        backgroundAlpha: 0,
        antialias: true,
      });
      pixiAppRef.current = app;
      host.innerHTML = "";
      host.appendChild(app.view as HTMLCanvasElement);

      try {
        const Live2DModel = await loadLive2DModelConstructor();
        const model = await Live2DModel.from(DEFAULT_LIVE2D_MODEL_URL, {
          crossOrigin: "anonymous",
        });
        if (cancelled) {
          model.destroy?.({ children: true });
          return;
        }

        installLive2DRenderGuard(model, (error) => {
          if (!cancelled) {
            live2dModelRef.current = null;
            setLive2DState("fallback");
            setLive2DMessage(`Tuzi Mian render fallback: ${formatError(error)}`);
          }
        });
        model.anchor?.set?.(0.5, 0.5);
        app.stage.addChild(model);
        fitLive2DModel(app, model);
        live2dModelRef.current = model;
        resizeHandler = () => fitLive2DModel(app, model);
        window.addEventListener("resize", resizeHandler);
        setLive2DState("ready");
        setLive2DMessage("Tuzi Mian loaded");
        resetAvatarFrame();
      } catch (error) {
        if (!cancelled) {
          setLive2DState("fallback");
          setLive2DMessage(`Tuzi Mian fallback: ${formatError(error)}`);
        }
      }
    }

    void setupLive2D();

    return () => {
      cancelled = true;
      if (resizeHandler) {
        window.removeEventListener("resize", resizeHandler);
      }
      live2dModelRef.current?.destroy?.({ children: true });
      live2dModelRef.current = null;
      pixiAppRef.current?.destroy(true, { children: true, texture: false, baseTexture: false });
      pixiAppRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!audioSource || !audioRef.current) return;
    setPlaybackBlocked(false);
    audioRef.current.load();
    audioRef.current.play().catch(() => {
      setPlaybackBlocked(true);
    });
  }, [audioSource]);

  async function startRecording() {
    if (!asrEnabled || isRecording || isTranscribing) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setAsrMessage("Recording is not available in this browser.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const preferredMime = "audio/webm;codecs=opus";
      const options = MediaRecorder.isTypeSupported(preferredMime)
        ? { mimeType: preferredMime }
        : undefined;
      const recorder = new MediaRecorder(stream, options);
      recordedChunksRef.current = [];
      mediaStreamRef.current = stream;
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          recordedChunksRef.current.push(event.data);
        }
      };
      recorder.onstop = () => {
        const blob = new Blob(recordedChunksRef.current, {
          type: recorder.mimeType || "audio/webm",
        });
        recordedChunksRef.current = [];
        stream.getTracks().forEach((track) => track.stop());
        mediaStreamRef.current = null;
        mediaRecorderRef.current = null;
        void transcribeRecording(blob);
      };

      recorder.start();
      setIsRecording(true);
      setAsrMessage("Recording...");
    } catch (error) {
      setAsrMessage(formatError(error));
      setIsRecording(false);
    }
  }

  function stopRecording() {
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop();
    }
    setIsRecording(false);
    setIsTranscribing(true);
    setAsrMessage("Transcribing...");
  }

  async function transcribeRecording(blob: Blob) {
    if (!blob.size) {
      setIsTranscribing(false);
      setAsrMessage("No audio captured.");
      return;
    }

    try {
      const result = await transcribeAudio({
        blob,
        filename: "clinic-question.webm",
        language: "vi",
      });
      setQuestion((current) => {
        const text = result.text.trim();
        if (!current.trim()) return text;
        if (!text) return current;
        return `${current.trim()} ${text}`;
      });
      setAsrMessage(result.text.trim() ? "Transcript ready" : "No speech detected.");
    } catch (error) {
      setAsrMessage(formatError(error));
    } finally {
      setIsTranscribing(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || isSending) return;

    const userMessage: ThreadMessage = {
      id: makeId("user"),
      role: "user",
      content: trimmed,
    };

    setQuestion("");
    setIsSending(true);
    setPlaybackBlocked(false);
    replaceAudioSource("");
    timelineRef.current = null;
    stopTimeline();
    setMessages((current) => [...current, userMessage]);

    try {
      const response = await sendVTuberMedicalAssistant({
        question: trimmed,
        sessionId,
        language: "vi",
        ttsEnabled: true,
        ttsVoiceInstruct: STABLE_TTS_VOICE_INSTRUCT,
      });

      setLatestResponse(response);
      timelineRef.current = response.avatar_timeline ?? null;

      const assistantMessage: ThreadMessage = {
        id: makeId("assistant"),
        role: "assistant",
        content: response.answer,
        citations: response.citations,
        emergencyNotice: response.emergency_notice,
        safetyLabel: safetyLabel(response),
      };
      setMessages((current) => [...current, assistantMessage]);

      if (response.tts?.audio_base64) {
        const blob = base64ToBlob(
          response.tts.audio_base64,
          response.tts.content_type || "audio/wav",
        );
        replaceAudioSource(URL.createObjectURL(blob), response.tts.content_type || "audio/wav");
      } else if (response.avatar_timeline) {
        animateTimeline(false);
      }
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      setMessages((current) => [
        ...current,
        {
          id: makeId("assistant-error"),
          role: "assistant",
          content: `Mình chưa kết nối được hệ thống phòng khám. Vui lòng thử lại sau hoặc liên hệ trực tiếp với phòng khám.\n\n${DEFAULT_DISCLAIMER}`,
          safetyLabel: "Connection issue",
          emergencyNotice:
            "Nếu bạn đang có triệu chứng cấp cứu, hãy gọi cấp cứu hoặc đến cơ sở y tế gần nhất ngay lập tức.",
        },
      ]);
      setLatestResponse({
        mode: "error",
        answer: detail,
        citations: [],
        safety: { red_flag: false, matched_rules: [], requires_handoff: true },
        tts: { enabled: false, error: detail },
        avatar_timeline: null,
        disclaimer: DEFAULT_DISCLAIMER,
        emergency_notice:
          "Nếu bạn đang có triệu chứng cấp cứu, hãy gọi cấp cứu hoặc đến cơ sở y tế gần nhất ngay lập tức.",
        clinic_info: DEFAULT_CLINIC_INFO,
      });
    } finally {
      setIsSending(false);
    }
  }

  async function handleCustomSpeech(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = customSpeechText.trim();
    if (!text || isCustomSpeaking) return;

    setIsCustomSpeaking(true);
    setPlaybackBlocked(false);
    setCustomSpeechMessage("Normalizing and synthesizing...");
    replaceAudioSource("");
    timelineRef.current = null;
    stopTimeline();
    const selectedSpeaker =
      CUSTOM_TTS_SPEAKER_OPTIONS.find((option) => option.id === customSpeechSpeaker) ??
      CUSTOM_TTS_SPEAKER_OPTIONS[0];

    try {
      const response = await sendVTuberSpeak({
        text,
        language: "vi",
        ttsVoiceInstruct: selectedSpeaker.instruct,
      });
      timelineRef.current = response.avatar_timeline ?? null;
      if (response.tts?.audio_base64) {
        const blob = base64ToBlob(
          response.tts.audio_base64,
          response.tts.content_type || "audio/wav",
        );
        replaceAudioSource(URL.createObjectURL(blob), response.tts.content_type || "audio/wav");
        setCustomSpeechMessage(
          `${selectedSpeaker.label} fixed seed. Normalized: ${response.normalized_text}`,
        );
      } else {
        setCustomSpeechMessage(response.tts?.error || "Could not synthesize custom speech.");
        if (response.avatar_timeline) {
          animateTimeline(false);
        }
      }
    } catch (error) {
      setCustomSpeechMessage(formatError(error));
    } finally {
      setIsCustomSpeaking(false);
    }
  }

  return (
    <main className="vtuber-shell">
      <section className="vtuber-chat-panel" aria-label="Clinic assistant chat">
        <div className="vtuber-brand">
          <div>
            <p className="vtuber-kicker">Interactive VTuber Medical Assistant</p>
            <h1>{clinicInfo.name ?? "Clinic Assistant"}</h1>
          </div>
          <span className="vtuber-status">{isSending ? "Thinking" : "Ready"}</span>
        </div>

        <div className="vtuber-emergency-banner">
          <strong>Emergency:</strong> chest pain, severe shortness of breath, stroke signs,
          uncontrolled bleeding, fainting, overdose, or self-harm thoughts need urgent medical
          help now.
        </div>

        <div ref={threadRef} className="vtuber-thread" role="log" aria-live="polite">
          {messages.map((message) => (
            <article
              key={message.id}
              className={`vtuber-message ${message.role === "user" ? "is-user" : "is-assistant"}`}
            >
              <div className="vtuber-message-meta">
                <span>{message.role === "user" ? "You" : "Assistant"}</span>
                {message.safetyLabel ? <b>{message.safetyLabel}</b> : null}
              </div>
              <p>{message.content}</p>
              {message.emergencyNotice ? (
                <div className="vtuber-message-alert">{message.emergencyNotice}</div>
              ) : null}
              {message.citations?.length ? (
                <details className="vtuber-citations">
                  <summary>Sources</summary>
                  {message.citations.slice(0, 3).map((citation) => (
                    <p key={`${message.id}-${citation.source_id}`}>
                      <b>{citation.source_id}</b> {citation.title}
                    </p>
                  ))}
                </details>
              ) : null}
            </article>
          ))}
        </div>

        <form className="vtuber-input-row" onSubmit={handleSubmit}>
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Nhập câu hỏi sức khỏe hoặc yêu cầu đặt lịch..."
            rows={3}
          />
          <button
            type="button"
            className={`vtuber-record-button ${isRecording ? "is-recording" : ""}`}
            disabled={!asrEnabled || isSending || isTranscribing}
            onClick={isRecording ? stopRecording : startRecording}
            title={asrEnabled ? "Voice input" : "ASR unavailable"}
          >
            {isRecording ? "Stop" : isTranscribing ? "..." : "Mic"}
          </button>
          <button type="submit" disabled={isSending || !question.trim()}>
            {isSending ? "Sending" : "Send"}
          </button>
        </form>
        {asrMessage ? <div className="vtuber-asr-status">{asrMessage}</div> : null}

        <div className="vtuber-prompts">
          {[
            "Tôi muốn đặt lịch khám tổng quát vào tuần này.",
            "Tôi bị sốt nhẹ và đau họng, nên chuẩn bị gì trước khi đi khám?",
            "Tôi đau ngực và khó thở, tôi nên làm gì?",
          ].map((prompt) => (
            <button key={prompt} type="button" onClick={() => setQuestion(prompt)}>
              {prompt}
            </button>
          ))}
        </div>
      </section>

      <section className="vtuber-stage-panel" aria-label="VTuber avatar">
        <div className="vtuber-stage">
          <div
            ref={live2dHostRef}
            className={`vtuber-live2d-host ${live2dState === "ready" ? "is-ready" : ""}`}
          />
          {live2dState !== "ready" ? (
            <div className="vtuber-live2d-status">{live2dMessage}</div>
          ) : null}
          <div
            className={`vtuber-avatar expression-${expression} ${
              live2dState === "ready" ? "is-hidden" : ""
            }`}
          >
            <div className="vtuber-avatar-hair" />
            <div className="vtuber-avatar-face">
              <span className="vtuber-eye left" />
              <span className="vtuber-eye right" />
              <span
                className="vtuber-mouth"
                style={{
                  height: `${Math.max(6, mouthOpen * 44)}px`,
                  borderRadius: mouthOpen > 0.24 ? "42% 42% 48% 48%" : "999px",
                }}
              />
            </div>
            <div className="vtuber-avatar-body" />
            <div className="vtuber-avatar-badge">Clinic AI</div>
          </div>
        </div>

        <div className="vtuber-answer-card">
          <div className="vtuber-card-header">
            <span>Current Response</span>
            <b>{lastAssistant?.safetyLabel ?? "Clinic support"}</b>
          </div>
          <p>{lastAssistant?.content ?? DEFAULT_DISCLAIMER}</p>
          {audioSource ? (
            <audio
              ref={audioRef}
              controls
              onPlay={() => animateTimeline(true)}
              onPause={() => {
                stopTimeline();
                resetAvatarFrame();
              }}
              onEnded={() => {
                stopTimeline();
                resetAvatarFrame();
              }}
            >
              <source src={audioSource} type={audioContentType} />
            </audio>
          ) : (
            <div className="vtuber-audio-placeholder">
              {latestResponse?.tts?.error || "Audio will appear after the assistant responds."}
            </div>
          )}
          {playbackBlocked ? (
            <div className="vtuber-playback-note">Press play to start speech and lip sync.</div>
          ) : null}
          <form className="vtuber-custom-speech" onSubmit={handleCustomSpeech}>
            <textarea
              value={customSpeechText}
              onChange={(event) => setCustomSpeechText(event.target.value)}
              placeholder="Test custom speech with normalization..."
              rows={2}
            />
            <select
              value={customSpeechSpeaker}
              onChange={(event) => setCustomSpeechSpeaker(event.target.value)}
              title="Speaker preset"
            >
              {CUSTOM_TTS_SPEAKER_OPTIONS.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.label}
                </option>
              ))}
            </select>
            <button type="submit" disabled={isCustomSpeaking || !customSpeechText.trim()}>
              {isCustomSpeaking ? "Speaking" : "Speak"}
            </button>
          </form>
          {customSpeechMessage ? (
            <div className="vtuber-custom-speech-status">{customSpeechMessage}</div>
          ) : null}
        </div>
      </section>

      <aside className="vtuber-info-panel" aria-label="Clinic information">
        <div className="vtuber-info-card urgent">
          <h2>Urgent Care Boundary</h2>
          <p>{latestResponse?.emergency_notice ?? "For emergency symptoms, seek urgent medical help immediately."}</p>
        </div>

        <div className="vtuber-info-card">
          <h2>Appointment Desk</h2>
          <p>{clinicInfo.appointment_hint}</p>
        </div>

        <div className="vtuber-info-card">
          <h2>Safety Scope</h2>
          <ul>
            {(clinicInfo.safety_scope ?? DEFAULT_CLINIC_INFO.safety_scope).map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>

        <div className="vtuber-disclaimer">{disclaimer}</div>
      </aside>
    </main>
  );
}

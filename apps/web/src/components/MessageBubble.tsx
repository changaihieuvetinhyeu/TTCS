import { useEffect, useMemo, useState } from "react";
import { synthesizeSpeech } from "../lib/api";
import type { TTSSettings, UIMessage } from "../lib/types";
import { InlineCitationText } from "./CitationList";
import { buildVoiceInstruct } from "./TTSSettingsPanel";
import iconImage from "../../images/Icon.png";

type Props = {
  message: UIMessage;
  ttsEnabled?: boolean;
  ttsLanguage?: string;
  ttsSettings?: TTSSettings;
  onFeedback?: (messageId: string, feedback: "like" | "dislike") => void;
};

const THINKING_LINES = [
  "Chatbot đang tổng hợp tài liệu",
  "Hệ thống đang kiểm tra nội dung phù hợp",
  "Đang ghép câu trả lời theo ngữ cảnh hội thoại",
  "Hãy chờ một chút nhé",
  "Clinic AI đang rà lại nguồn liên quan",
];

function splitParagraphs(content: string) {
  const cleaned = content.trim();
  if (!cleaned) return [];
  return cleaned.split(/\n{2,}/).filter(Boolean);
}

export default function MessageBubble({
  message,
  ttsEnabled = false,
  ttsLanguage = "vi",
  ttsSettings,
  onFeedback,
}: Props) {
  const isUser = message.role === "user";
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);
  const [audioLoading, setAudioLoading] = useState(false);
  const [thinkingIndex, setThinkingIndex] = useState(0);
  const [copied, setCopied] = useState(false);

  const paragraphs = useMemo(() => splitParagraphs(message.content), [message.content]);

  useEffect(() => {
    if (!message.tts?.audio_base64 || !message.tts?.content_type) return;

    const byteChars = atob(message.tts.audio_base64);
    const bytes = new Uint8Array(byteChars.length);
    for (let i = 0; i < byteChars.length; i += 1) {
      bytes[i] = byteChars.charCodeAt(i);
    }

    const blob = new Blob([bytes], { type: message.tts.content_type });
    const nextUrl = URL.createObjectURL(blob);
    setAudioUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return nextUrl;
    });
    setAudioError(message.tts.error ?? null);
  }, [message.tts]);

  useEffect(() => {
    return () => {
      if (audioUrl) {
        URL.revokeObjectURL(audioUrl);
      }
    };
  }, [audioUrl]);

  useEffect(() => {
    if (message.status !== "thinking") return undefined;

    const interval = window.setInterval(() => {
      setThinkingIndex((prev) => (prev + 1) % THINKING_LINES.length);
    }, 1700);

    return () => window.clearInterval(interval);
  }, [message.status]);

  useEffect(() => {
    if (!copied) return undefined;

    const timeout = window.setTimeout(() => {
      setCopied(false);
    }, 1600);

    return () => window.clearTimeout(timeout);
  }, [copied]);

  async function handleSpeak() {
    if (!ttsEnabled || isUser || audioLoading) return;
    if (audioUrl) return;

    setAudioLoading(true);
    setAudioError(null);

    try {
      const blob = await synthesizeSpeech({
        text: message.content,
        voiceInstruct: ttsSettings ? buildVoiceInstruct(ttsSettings) : undefined,
        language: ttsLanguage,
      });

      if (audioUrl) {
        URL.revokeObjectURL(audioUrl);
      }

      setAudioUrl(URL.createObjectURL(blob));
    } catch (err: any) {
      setAudioError(err?.message ?? "Không tổng hợp được giọng nói");
    } finally {
      setAudioLoading(false);
    }
  }

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
    } catch {
      setAudioError("Không sao chép được nội dung.");
    }
  }

  const isFinished = !message.status || message.status === "ready";

  function renderAssistantContent() {
    if (!paragraphs.length) {
      return (
        <div className="space-y-2">
          <p className="leading-[1.6] m-0 whitespace-pre-wrap">
            <InlineCitationText
              text={message.content}
              citations={message.citations}
              keyPrefix={`${message.id}-paragraph-0`}
            />
          </p>
        </div>
      );
    }

    return (
      <div className="space-y-5">
        {paragraphs.map((paragraph, paragraphIndex) => (
          <p
            key={`${message.id}-paragraph-${paragraphIndex}`}
            className="leading-[1.6] m-0 whitespace-pre-wrap"
          >
            <InlineCitationText
              text={paragraph}
              citations={message.citations}
              keyPrefix={`${message.id}-paragraph-${paragraphIndex}`}
            />
          </p>
        ))}
      </div>
    );
  }

  // ── User message ──
  if (isUser) {
    return (
      <div className="flex flex-col gap-2 max-w-[80%] self-end ml-auto items-end">
        {message.attachment ? (
          <div className="flex items-center gap-3 p-3 pr-5 bg-surface-container-high dark:bg-[#303134] rounded-2xl mb-1 shadow-sm">
            {message.attachment.dataUrl ? (
              <img src={message.attachment.dataUrl} alt={message.attachment.name} className="w-14 h-14 object-cover rounded-xl" />
            ) : (
              <div className="w-14 h-14 bg-surface-container dark:bg-[#444652] flex items-center justify-center rounded-xl text-outline">
                <span className="material-symbols-outlined text-[22px]">image</span>
              </div>
            )}
            <div className="flex flex-col">
               <span className="text-sm font-semibold max-w-[150px] truncate leading-tight text-on-surface dark:text-[#e0e3e7]">{message.attachment.name}</span>
               <span className="text-xs text-on-surface-variant dark:text-[#9ca3af] mt-0.5">Ảnh đính kèm</span>
            </div>
          </div>
        ) : null}
        <div className="bg-surface-container-high dark:bg-[#303134] text-on-surface dark:text-[#e0e3e7] px-6 py-4 rounded-[1.75rem] rounded-br-[0.375rem] text-[1rem] leading-[1.7] font-medium">
            {message.content}
        </div>
      </div>
    );
  }

  // ── Thinking state: spinner at avatar position ──
  if (message.status === "thinking") {
    return (
      <div className="flex gap-5 max-w-[90%]">
        <div className="flex-shrink-0 mt-0.5">
          <div className="gemini-spinner" style={{ width: 40, height: 40 }}>
            <div className="spinner-ring" />
            <img src={iconImage} alt="Clinic AI" className="h-5 w-5 object-contain rounded-full relative z-10" />
          </div>
        </div>
        <div className="flex flex-col justify-center gap-1 py-1">
          <span className="text-[0.95rem] font-semibold text-on-surface dark:text-[#e0e3e7]">{THINKING_LINES[thinkingIndex]}</span>
          <span className="text-xs text-on-surface-variant dark:text-[#9ca3af]">{THINKING_LINES[(thinkingIndex + 2) % THINKING_LINES.length]}</span>
        </div>
      </div>
    );
  }

  // ── Assistant message (streaming or ready) — NO background bubble ──
  return (
    <div className="flex gap-5 max-w-[90%]">
      {/* Avatar — Icon.png only, no background */}
      <div className="flex-shrink-0 mt-0.5">
        <img src={iconImage} alt="Clinic AI" className="w-10 h-10 object-contain rounded-full" />
      </div>

      {/* Content — no background, renders directly on main bg */}
      <div className="flex-1 min-w-0 space-y-3">
        <div className="text-on-surface dark:text-[#e0e3e7] text-[1rem] leading-[1.75]">
          {renderAssistantContent()}
        </div>

        {/* Action buttons — outside bubble, on main background */}
        {isFinished && (
        <div className="flex flex-wrap items-center gap-1.5 -ml-1">
          <button type="button" className={`gemini-action-btn ${message.feedback === 'like' ? 'bg-primary-fixed/30 dark:bg-[#b8c4ff]/15 text-on-primary-fixed dark:text-[#b8c4ff]' : ''}`} onClick={() => onFeedback?.(message.id, "like")}>
             <span className="material-symbols-outlined text-[18px]">thumb_up</span>
          </button>
          <button type="button" className={`gemini-action-btn ${message.feedback === 'dislike' ? 'bg-error-container/30 dark:bg-red-500/15 text-on-error-container dark:text-red-400' : ''}`} onClick={() => onFeedback?.(message.id, "dislike")}>
             <span className="material-symbols-outlined text-[18px]">thumb_down</span>
          </button>
          <button type="button" className="gemini-action-btn" onClick={handleCopy}>
             <span className="material-symbols-outlined text-[18px]">{copied ? "check" : "content_copy"}</span>
          </button>
          {ttsEnabled ? (
            <button type="button" className="gemini-action-btn" onClick={handleSpeak} disabled={audioLoading}>
               <span className="material-symbols-outlined text-[18px]">volume_up</span>
            </button>
          ) : null}
        </div>
        )}

        {isFinished && ttsEnabled ? (
          <div className="mt-2">
             {audioError ? <div className="text-error text-xs mb-2 font-medium">{audioError}</div> : null}
             {audioUrl ? <audio className="w-full max-w-sm h-8" controls src={audioUrl} /> : null}
          </div>
        ) : null}

      </div>
    </div>
  );
}

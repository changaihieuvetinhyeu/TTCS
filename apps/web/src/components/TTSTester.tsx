import { ChangeEvent, FormEvent, useEffect, useMemo, useState } from "react";
import { testTTS } from "../lib/api";
import type { TTSConfig, TTSSettings, TTSTestResponse } from "../lib/types";
import { buildVoiceInstruct } from "./TTSSettingsPanel";

type Props = {
  config: TTSConfig | null;
  settings: TTSSettings | null;
};

const SAMPLE_TEXT =
  "Bệnh nhân uống 1/2 viên thuốc lúc 7h sáng, HA 120/80 mmHg. [S1]";

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function base64ToObjectUrl(base64: string, contentType: string) {
  const byteChars = atob(base64);
  const bytes = new Uint8Array(byteChars.length);
  for (let i = 0; i < byteChars.length; i += 1) {
    bytes[i] = byteChars.charCodeAt(i);
  }
  return URL.createObjectURL(new Blob([bytes], { type: contentType }));
}

function getDefaultVoiceSettings(config: TTSConfig | null): TTSSettings {
  return {
    gender: config?.voice_options.gender[0]?.value ?? "female",
    age: config?.voice_options.age[0]?.value ?? "young adult",
    pitch: config?.voice_options.pitch[1]?.value ?? "moderate pitch",
    style: config?.voice_options.style[0]?.value ?? "",
  };
}

export default function TTSTester({ config, settings }: Props) {
  const [text, setText] = useState(SAMPLE_TEXT);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TTSTestResponse | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [voiceSettings, setVoiceSettings] = useState<TTSSettings>(() => getDefaultVoiceSettings(config));

  const available = Boolean(config?.enabled);
  const voiceInstruct = useMemo(() => {
    if (voiceSettings) return buildVoiceInstruct(voiceSettings);
    return config?.default_voice_instruct ?? "female, young adult, moderate pitch";
  }, [config?.default_voice_instruct, voiceSettings]);

  useEffect(() => {
    setVoiceSettings(settings ?? getDefaultVoiceSettings(config));
  }, [config, settings]);

  useEffect(() => {
    return () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl);
    };
  }, [audioUrl]);

  function updateVoice(field: keyof TTSSettings) {
    return (event: ChangeEvent<HTMLSelectElement>) => {
      setVoiceSettings((prev) => ({
        ...prev,
        [field]: event.target.value,
      }));
    };
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || loading || !available) return;

    setLoading(true);
    setError(null);
    setResult(null);
    setAudioUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });

    try {
      const nextResult = await testTTS({
        text: trimmed,
        voiceInstruct,
        language: config?.language ?? "vi",
      });
      setResult(nextResult);
      setAudioUrl(base64ToObjectUrl(nextResult.audio_base64, nextResult.content_type));
    } catch (err: any) {
      setError(err?.message ?? "Không gọi được T2S test.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="w-full max-w-5xl mx-auto py-4 space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold text-on-surface dark:text-[#e0e3e7] tracking-tight">
            T2S Test
          </h1>
          <div className="mt-1 text-sm text-on-surface-variant dark:text-[#9ca3af]">
            Voice profile:{" "}
            <code className="font-mono text-xs bg-surface-container-high dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] px-2 py-1 rounded-md">
              {voiceInstruct}
            </code>
          </div>
        </div>
        <div className="flex items-center gap-2 text-sm text-on-surface-variant dark:text-[#9ca3af]">
          <span
            className={`h-2.5 w-2.5 rounded-full ${available ? "bg-green-500" : "bg-red-500"}`}
            aria-hidden="true"
          />
          <span>{available ? "TTS ready" : "TTS off"}</span>
        </div>
      </div>

      <form
        className="bg-surface dark:bg-[#1f2123] border border-outline-variant/30 dark:border-[#444652]/30 rounded-2xl shadow-sm overflow-hidden"
        onSubmit={handleSubmit}
      >
        <div className="p-5 border-b border-outline-variant/25 dark:border-[#444652]/25">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
            <div>
              <div className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7]">
                Tùy chỉnh giọng
              </div>
              <div className="text-xs text-on-surface-variant dark:text-[#9ca3af] mt-1">
                Các lựa chọn này chỉ áp dụng cho lần test T2S trong màn này.
              </div>
            </div>
            <button
              type="button"
              className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-full text-xs font-semibold text-[#00278d] dark:text-[#b8c4ff] hover:bg-surface-container-high dark:hover:bg-[#2d3134] transition-colors disabled:opacity-50"
              onClick={() => setVoiceSettings(settings ?? getDefaultVoiceSettings(config))}
              disabled={loading}
            >
              <span className="material-symbols-outlined text-[16px]">tune</span>
              Khôi phục
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-on-surface dark:text-[#e0e3e7]">
                Giới tính
              </label>
              <select
                value={voiceSettings.gender}
                onChange={updateVoice("gender")}
                disabled={!available || loading}
                className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
              >
                {(config?.voice_options.gender ?? []).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-on-surface dark:text-[#e0e3e7]">
                Độ tuổi
              </label>
              <select
                value={voiceSettings.age}
                onChange={updateVoice("age")}
                disabled={!available || loading}
                className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
              >
                {(config?.voice_options.age ?? []).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-on-surface dark:text-[#e0e3e7]">
                Tông giọng
              </label>
              <select
                value={voiceSettings.pitch}
                onChange={updateVoice("pitch")}
                disabled={!available || loading}
                className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
              >
                {(config?.voice_options.pitch ?? []).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-on-surface dark:text-[#e0e3e7]">
                Kiểu nói
              </label>
              <select
                value={voiceSettings.style}
                onChange={updateVoice("style")}
                disabled={!available || loading}
                className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
              >
                {(config?.voice_options.style ?? []).map((option) => (
                  <option key={option.value || "normal"} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        <div className="p-5 border-b border-outline-variant/25 dark:border-[#444652]/25">
          <label className="block text-sm font-semibold text-on-surface dark:text-[#e0e3e7] mb-2">
            Text input
          </label>
          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            rows={8}
            maxLength={12000}
            disabled={loading}
            className="w-full resize-y min-h-[180px] rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] px-4 py-3 text-sm leading-6 focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60"
          />
          <div className="mt-2 flex items-center justify-between gap-3 text-xs text-on-surface-variant dark:text-[#9ca3af]">
            <span>{text.length.toLocaleString("vi-VN")} / 12.000 ký tự</span>
            <button
              type="button"
              className="inline-flex items-center gap-1 px-2 py-1 rounded-full hover:bg-surface-container-high dark:hover:bg-[#2d3134] transition-colors"
              onClick={() => setText(SAMPLE_TEXT)}
              disabled={loading}
            >
              <span className="material-symbols-outlined text-[16px]">restart_alt</span>
              Mẫu
            </button>
          </div>
        </div>

        <div className="p-5 flex flex-col sm:flex-row sm:items-center gap-3">
          <button
            type="submit"
            disabled={loading || !available || !text.trim()}
            className="inline-flex items-center justify-center gap-2 px-5 py-3 rounded-full bg-[#00278d] text-white text-sm font-semibold hover:opacity-90 active:scale-95 transition-all disabled:opacity-50 disabled:cursor-not-allowed disabled:active:scale-100"
          >
            <span className="material-symbols-outlined text-[20px]">
              {loading ? "hourglass_top" : "graphic_eq"}
            </span>
            {loading ? "Đang tổng hợp..." : "Tổng hợp audio"}
          </button>
          {audioUrl ? (
            <audio className="w-full sm:flex-1 min-w-0" src={audioUrl} controls preload="metadata" />
          ) : (
            <div className="text-sm text-on-surface-variant dark:text-[#9ca3af]">
              Audio sẽ xuất hiện sau khi tổng hợp.
            </div>
          )}
        </div>
      </form>

      {error ? (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300 px-4 py-3 text-sm">
          {error}
        </div>
      ) : null}

      {result ? (
        <div className="grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-5">
          <div className="bg-surface dark:bg-[#1f2123] border border-outline-variant/30 dark:border-[#444652]/30 rounded-2xl p-5 space-y-4">
            <div>
              <div className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7] mb-2">
                Normalized text
              </div>
              <div className="rounded-xl bg-surface-container-low dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] p-4 text-sm leading-6 whitespace-pre-wrap break-words">
                {result.normalized_text}
              </div>
            </div>
            <div>
              <div className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7] mb-2">
                Synthesis text
              </div>
              <div className="rounded-xl bg-surface-container-low dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] p-4 text-sm leading-6 whitespace-pre-wrap break-words">
                {result.synthesis_text}
              </div>
            </div>
          </div>

          <div className="bg-surface dark:bg-[#1f2123] border border-outline-variant/30 dark:border-[#444652]/30 rounded-2xl p-5">
            <div className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7] mb-4">
              Metadata
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-3 text-sm">
              <dt className="text-on-surface-variant dark:text-[#9ca3af]">Type</dt>
              <dd className="text-on-surface dark:text-[#e0e3e7] text-right break-all">{result.content_type}</dd>
              <dt className="text-on-surface-variant dark:text-[#9ca3af]">Size</dt>
              <dd className="text-on-surface dark:text-[#e0e3e7] text-right">{formatBytes(result.audio_bytes)}</dd>
              <dt className="text-on-surface-variant dark:text-[#9ca3af]">Latency</dt>
              <dd className="text-on-surface dark:text-[#e0e3e7] text-right">{result.latency_ms.toLocaleString("vi-VN")} ms</dd>
              <dt className="text-on-surface-variant dark:text-[#9ca3af]">Language</dt>
              <dd className="text-on-surface dark:text-[#e0e3e7] text-right">{result.language}</dd>
            </dl>
          </div>
        </div>
      ) : null}
    </section>
  );
}

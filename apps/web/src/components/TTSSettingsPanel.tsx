import type { ChangeEvent } from "react";
import type { TTSConfig, TTSSettings } from "../lib/types";

type Props = {
  config: TTSConfig | null;
  available: boolean;
  enabled: boolean;
  onToggleEnabled: (enabled: boolean) => void;
  settings: TTSSettings;
  onChange: (next: TTSSettings) => void;
};

export function buildVoiceInstruct(settings: TTSSettings): string {
  return [settings.gender, settings.age, settings.pitch, settings.style]
    .map((item) => item.trim())
    .filter(Boolean)
    .join(", ");
}

export default function TTSSettingsPanel({
  config,
  available,
  enabled,
  onToggleEnabled,
  settings,
  onChange,
}: Props) {
  function update(field: keyof TTSSettings) {
    return (event: ChangeEvent<HTMLSelectElement>) => {
      onChange({
        ...settings,
        [field]: event.target.value,
      });
    };
  }

  return (
    <div className="flex flex-col gap-6">
      {/* Header toggle */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex-1 min-w-0">
          <div className="text-base font-bold text-on-surface dark:text-[#e0e3e7]">Text-to-Speech</div>
          <div className="text-sm text-on-surface-variant dark:text-[#9ca3af] mt-1 leading-relaxed">
            Tinh chỉnh giọng đọc cho phản hồi của chatbot. Cấu hình này chỉ áp dụng cho tiếng Việt.
          </div>
        </div>
        <label className="flex items-center gap-2 cursor-pointer shrink-0">
          <div className={`theme-toggle ${enabled ? 'active' : ''}`} onClick={() => onToggleEnabled(!enabled)}>
            <div className="toggle-knob" />
          </div>
          <span className="text-sm font-medium text-on-surface dark:text-[#e0e3e7] whitespace-nowrap">
            {enabled ? "Đã bật" : "Đang tắt"}
          </span>
        </label>
      </div>

      {!available ? (
        <div className="bg-surface-container dark:bg-[#2d3134] rounded-xl p-4 text-sm text-on-surface-variant dark:text-[#9ca3af] leading-relaxed">
          TTS backend hiện chưa bật trên server. Khi server khả dụng, bạn có thể bật trực tiếp tại đây.
        </div>
      ) : null}

      {/* Voice option grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div className="flex flex-col gap-1.5">
          <label className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7]">Giới tính</label>
          <select
            value={settings.gender}
            onChange={update("gender")}
            disabled={!available || !enabled}
            className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
          >
            {(config?.voice_options.gender ?? []).map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7]">Độ tuổi</label>
          <select
            value={settings.age}
            onChange={update("age")}
            disabled={!available || !enabled}
            className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
          >
            {(config?.voice_options.age ?? []).map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7]">Tông giọng</label>
          <select
            value={settings.pitch}
            onChange={update("pitch")}
            disabled={!available || !enabled}
            className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
          >
            {(config?.voice_options.pitch ?? []).map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label className="text-sm font-semibold text-on-surface dark:text-[#e0e3e7]">Kiểu nói</label>
          <select
            value={settings.style}
            onChange={update("style")}
            disabled={!available || !enabled}
            className="w-full px-3 py-2.5 rounded-xl border border-outline-variant/30 dark:border-[#444652] bg-surface-container-lowest dark:bg-[#2d3134] text-on-surface dark:text-[#e0e3e7] text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
          >
            {(config?.voice_options.style ?? []).map((option) => (
              <option key={option.value || "normal"} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>
      </div>

      {/* Voice profile preview */}
      <div className="bg-surface-container dark:bg-[#2d3134] rounded-xl p-4 text-sm text-on-surface-variant dark:text-[#9ca3af]">
        Voice profile: <code className="font-mono text-on-surface dark:text-[#e0e3e7] bg-surface-container-high dark:bg-[#444652] px-2 py-0.5 rounded-md text-xs">{buildVoiceInstruct(settings)}</code>
      </div>
    </div>
  );
}

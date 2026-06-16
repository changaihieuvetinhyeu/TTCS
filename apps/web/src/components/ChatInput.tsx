import { ChangeEvent, FormEvent, useEffect, useRef, useState } from "react";

import { transcribeAudio } from "../lib/api";
import { prepareVisionImage } from "../lib/prepareVisionImage";
import type { ChatAttachment } from "../lib/types";

type Props = {
  onSend: (payload: { question: string; attachment?: ChatAttachment }) => Promise<void>;
  disabled?: boolean;
  asrAvailable?: boolean;
  ttsAvailable?: boolean;
  ttsEnabled?: boolean;
  onToggleTts: (enabled: boolean) => void;
  onOpenSettings: () => void;
};

const DEFAULT_IMAGE_PROMPT = "Mô tả ảnh này bằng tiếng Việt và nêu các chi tiết đáng chú ý.";

function pickRecordingMimeType() {
  if (typeof MediaRecorder === "undefined") return "";
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
    "audio/ogg",
  ];
  return candidates.find((value) => MediaRecorder.isTypeSupported(value)) ?? "";
}

function formatBytes(bytes?: number) {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function ChatInput({
  onSend,
  disabled,
  asrAvailable = false,
  ttsAvailable = false,
  ttsEnabled = false,
  onToggleTts,
  onOpenSettings,
}: Props) {
  const [value, setValue] = useState("");
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [asrError, setAsrError] = useState<string | null>(null);
  const [asrNotice, setAsrNotice] = useState<string | null>(null);
  const [attachment, setAttachment] = useState<ChatAttachment | null>(null);
  const [attachmentMenuOpen, setAttachmentMenuOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const mimeTypeRef = useRef("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const attachmentMenuRef = useRef<HTMLDivElement | null>(null);
  const toolsMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => {
      recorderRef.current?.stop();
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;

    textarea.style.height = "0px";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 220)}px`;
  }, [value]);

  useEffect(() => {
    function handlePointerDown(event: MouseEvent) {
      const target = event.target as Node;

      if (attachmentMenuRef.current && !attachmentMenuRef.current.contains(target)) {
        setAttachmentMenuOpen(false);
      }

      if (toolsMenuRef.current && !toolsMenuRef.current.contains(target)) {
        setToolsOpen(false);
      }
    }

    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, []);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();

    const question = value.trim();
    if ((!question && !attachment) || disabled) return;

    setAsrNotice(null);
    setValue("");
    await onSend({
      question: question || DEFAULT_IMAGE_PROMPT,
      attachment: attachment ?? undefined,
    });
    setAttachment(null);
    setAttachmentMenuOpen(false);
    setToolsOpen(false);
  }

  async function handleRecordClick() {
    if (disabled || transcribing || !asrAvailable) return;

    if (recording) {
      recorderRef.current?.stop();
      return;
    }

    setAsrError(null);
    setAsrNotice(null);

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setAsrError("Trình duyệt này không hỗ trợ ghi âm.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = pickRecordingMimeType();
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);

      streamRef.current = stream;
      recorderRef.current = recorder;
      chunksRef.current = [];
      mimeTypeRef.current = recorder.mimeType || mimeType || "audio/webm";

      recorder.ondataavailable = (nextEvent) => {
        if (nextEvent.data.size > 0) {
          chunksRef.current.push(nextEvent.data);
        }
      };

      recorder.onerror = () => {
        setAsrError("Ghi âm thất bại.");
        setRecording(false);
      };

      recorder.onstop = async () => {
        setRecording(false);
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;

        const blob = new Blob(chunksRef.current, {
          type: mimeTypeRef.current || "audio/webm",
        });

        if (!blob.size) {
          setAsrError("Không thu được âm thanh.");
          return;
        }

        setTranscribing(true);
        setAsrError(null);

        try {
          const result = await transcribeAudio({
            blob,
            filename: mimeTypeRef.current.includes("mp4") ? "recording.mp4" : "recording.webm",
            language: "vi",
          });
          const transcript = result.text.trim();
          if (!transcript) {
            setAsrError("Không nhận dạng được nội dung.");
            return;
          }
          setValue((prev) => {
            const current = prev.trim();
            return current ? `${current}\n${transcript}` : transcript;
          });
          setAsrNotice("Đã điền transcript vào ô chat. Bạn có thể sửa lại rồi bấm Gửi.");
          requestAnimationFrame(() => {
            textareaRef.current?.focus();
            const length = textareaRef.current?.value.length ?? 0;
            textareaRef.current?.setSelectionRange(length, length);
          });
        } catch (error: any) {
          setAsrError(error.message ?? "Nhận dạng giọng nói thất bại.");
        } finally {
          setTranscribing(false);
        }
      };

      recorder.start();
      setRecording(true);
    } catch (error: any) {
      setAsrError(error.message ?? "Không thể truy cập microphone.");
    }
  }

  async function handleImageSelection(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;

    setAsrError(null);

    try {
      const prepared = await prepareVisionImage(file);
      setAttachment({
        kind: "image",
        name: file.name,
        dataUrl: prepared.dataUrl,
        width: prepared.width,
        height: prepared.height,
        bytes: prepared.bytes,
      });
      setAttachmentMenuOpen(false);
      requestAnimationFrame(() => textareaRef.current?.focus());
    } catch (error: any) {
      setAsrError(error?.message ?? "Không xử lý được ảnh đính kèm.");
    } finally {
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  }

  async function handlePaste(event: React.ClipboardEvent) {
    const items = event.clipboardData?.items;
    if (!items) return;

    for (const item of items) {
      if (item.type.startsWith("image/")) {
        event.preventDefault();
        const file = item.getAsFile();
        if (!file) continue;

        setAsrError(null);
        try {
          const prepared = await prepareVisionImage(file);
          setAttachment({
            kind: "image",
            name: file.name || "pasted-image.png",
            dataUrl: prepared.dataUrl,
            width: prepared.width,
            height: prepared.height,
            bytes: prepared.bytes,
          });
          setAttachmentMenuOpen(false);
          requestAnimationFrame(() => textareaRef.current?.focus());
        } catch (error: any) {
          setAsrError(error?.message ?? "Không xử lý được ảnh từ clipboard.");
        }
        return; // only handle the first image
      }
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-2 w-full relative group">
      <input
        ref={fileInputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={handleImageSelection}
        disabled={disabled || transcribing}
      />

      {(toolsOpen || attachmentMenuOpen || attachment || asrAvailable || asrNotice || asrError) && (
         <div className="absolute bottom-full left-0 right-0 mb-4 flex flex-col gap-2 pointer-events-none">
            {/* Attachment preview */}
            {attachment ? (
              <div className="self-start pointer-events-auto flex items-center gap-3 p-2 pr-4 bg-surface-container-high dark:bg-[#303134] rounded-2xl shadow-lg border border-outline-variant/20 dark:border-[#444652]/30 mb-2">
                {attachment.dataUrl ? (
                  <img src={attachment.dataUrl} alt={attachment.name} className="w-12 h-12 object-cover rounded-xl" />
                ) : (
                  <div className="w-12 h-12 bg-surface-container flex items-center justify-center rounded-xl text-outline">
                    <span className="material-symbols-outlined">image</span>
                  </div>
                )}
                <div className="flex flex-col">
                  <span className="text-sm font-semibold max-w-[150px] truncate leading-tight text-on-surface dark:text-[#e0e3e7]">{attachment.name}</span>
                  <span className="text-xs text-on-surface-variant dark:text-[#9ca3af]">
                    {attachment.width && attachment.height ? `${attachment.width}x${attachment.height}` : "Ảnh"}
                    {attachment.bytes ? ` • ${formatBytes(attachment.bytes)}` : ""}
                  </span>
                </div>
                <button type="button" className="p-1 rounded-full hover:bg-surface-container dark:hover:bg-[rgba(184,196,255,0.12)] transition-colors ml-2" onClick={() => setAttachment(null)}>
                  <span className="material-symbols-outlined text-on-surface-variant dark:text-[#9ca3af]">close</span>
                </button>
              </div>
            ) : null}

            {/* Menu tools */}
            <div className="flex items-end justify-between pointer-events-none w-full px-2" ref={attachmentMenuRef}>
              <div className="flex flex-col items-start gap-2 pointer-events-auto">
                 {attachmentMenuOpen && (
                   <div className="bg-surface-container-lowest dark:bg-[#303134] rounded-2xl shadow-xl w-48 border border-outline-variant/20 dark:border-[#444652]/30 overflow-hidden py-2 animate-in fade-in duration-200">
                     <button type="button" className="w-full flex items-center gap-3 px-4 py-3 hover:bg-surface-container dark:hover:bg-[rgba(184,196,255,0.12)] transition-colors text-left font-medium text-sm text-on-surface dark:text-[#e0e3e7]" onClick={() => { fileInputRef.current?.click(); setAttachmentMenuOpen(false); }}>
                        <span className="material-symbols-outlined">image</span>
                        Tải ảnh lên...
                     </button>
                     <button type="button" className="w-full flex items-center gap-3 px-4 py-3 hover:bg-surface-container dark:hover:bg-[rgba(184,196,255,0.12)] transition-colors text-left font-medium text-sm text-on-surface dark:text-[#e0e3e7]" onClick={() => { onOpenSettings(); setAttachmentMenuOpen(false); }}>
                        <span className="material-symbols-outlined">settings</span>
                        Cài đặt
                     </button>
                   </div>
                 )}
              </div>
            </div>

            {/* Error / notice toast */}
            {(asrNotice || asrError) ? (
              <div className={`self-center pointer-events-auto px-4 py-2 rounded-full text-xs font-semibold shadow-md ${asrError ? 'bg-error-container text-on-error-container' : 'bg-surface-container-high text-on-surface'}`}>
                {asrError || asrNotice}
              </div>
            ) : null}
         </div>
      )}

      <div className="bg-surface-container-lowest/90 dark:bg-[#303134] backdrop-blur-3xl rounded-[24px] p-2 pl-4 pr-2 flex items-end shadow-[0_8px_32px_rgba(24,28,31,0.06)] dark:shadow-[0_8px_32px_rgba(0,0,0,0.3)] ring-1 ring-outline-variant/15 dark:ring-[#444652]/30 w-full transition-all group-focus-within:ring-primary/30 dark:group-focus-within:ring-[#b8c4ff]/30 group-focus-within:shadow-lg">
        <button type="button" className="p-2.5 mb-1 text-[#5f7086] dark:text-[#9ca3af] hover:text-[#00165b] dark:hover:text-[#e0e3e7] hover:bg-[#f1f4f8] dark:hover:bg-[rgba(184,196,255,0.12)] transition-colors rounded-full flex items-center justify-center shrink-0 active:scale-95" onClick={() => setAttachmentMenuOpen(!attachmentMenuOpen)}>
           <span className="material-symbols-outlined text-[1.4rem]">add</span>
        </button>
        
        <textarea
          ref={textareaRef}
          rows={1}
          value={value}
          onChange={(event) => {
            setValue(event.target.value);
            if (asrNotice) setAsrNotice(null);
          }}
          placeholder="Ask A* Care anything..."
          disabled={disabled || transcribing}
          className="flex-1 bg-transparent border-none focus:ring-0 focus:outline-none text-on-surface dark:text-white placeholder:text-[#8a96a8] dark:placeholder:text-[#6b7280] text-base py-3.5 px-3 font-medium resize-none max-h-[200px] no-scrollbar leading-relaxed"
          onKeyDown={(e) => {
             if (e.key === 'Enter' && !e.shiftKey) {
               e.preventDefault();
               handleSubmit(e as unknown as FormEvent);
             }
          }}
          onPaste={handlePaste}
        />

        <div className="flex items-center gap-1.5 shrink-0 mb-1.5 ml-1">
          {asrAvailable ? (
            <button
              type="button"
              className={`p-2.5 rounded-full flex items-center justify-center transition-colors active:scale-95 ${recording ? 'bg-error-container text-error hover:bg-error-container' : transcribing ? 'bg-surface-container dark:bg-[#444652] text-primary dark:text-[#b8c4ff] hover:bg-surface-container-high' : 'text-[#5f7086] dark:text-[#9ca3af] hover:text-primary dark:hover:text-[#e0e3e7] hover:bg-[#f1f4f8] dark:hover:bg-[rgba(184,196,255,0.12)]'}`}
              onClick={handleRecordClick}
              disabled={disabled || transcribing}
            >
              <span className="material-symbols-outlined text-[1.25rem]">
                {transcribing ? "hourglass_top" : recording ? "radio_button_checked" : "mic"}
              </span>
            </button>
          ) : null}

          <button
            type="submit"
            disabled={disabled || transcribing || (!value.trim() && !attachment)}
            className={`h-10 w-10 rounded-full flex items-center justify-center transition-all active:scale-95 ${(!value.trim() && !attachment) ? 'bg-[#f1f4f8] dark:bg-[#444652] text-[#8a96a8] dark:text-[#6b7280] opacity-60' : 'text-primary dark:text-[#b8c4ff] bg-[#f0f0f0] dark:bg-[#444652] hover:bg-[#e0e0e0] dark:hover:bg-[rgba(184,196,255,0.2)]'}`}
          >
            <span className="material-symbols-outlined text-[1.25rem]" style={{fontVariationSettings: "'FILL' 1"}}>send</span>
          </button>
        </div>
      </div>
    </form>
  );
}

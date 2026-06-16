import { ChangeEvent, FormEvent, useState } from "react";
import { sendVisionTest } from "../lib/api";
import { prepareVisionImage, type PreparedVisionImage } from "../lib/prepareVisionImage";

const DEFAULT_PROMPT = "Mô tả ngắn gọn ảnh này bằng tiếng Việt và nêu các chi tiết đáng chú ý.";

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function VisionTester() {
  const [prompt, setPrompt] = useState(DEFAULT_PROMPT);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preparedImage, setPreparedImage] = useState<PreparedVisionImage | null>(null);
  const [fileName, setFileName] = useState<string>("");
  const [answer, setAnswer] = useState<string>("");
  const [model, setModel] = useState<string>("");

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    setError(null);
    setAnswer("");
    setModel("");

    if (!file) {
      setPreparedImage(null);
      setFileName("");
      return;
    }

    try {
      const prepared = await prepareVisionImage(file);
      setPreparedImage(prepared);
      setFileName(file.name);
    } catch (err: any) {
      setPreparedImage(null);
      setFileName("");
      setError(err?.message ?? "Không xử lý được ảnh");
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!preparedImage || !prompt.trim() || loading) return;

    setLoading(true);
    setError(null);

    try {
      const result = await sendVisionTest({
        prompt: prompt.trim(),
        imageDataUrl: preparedImage.dataUrl,
      });
      setAnswer(result.answer);
      setModel(result.model);
    } catch (err: any) {
      setError(err?.message ?? "Không gọi được vision endpoint");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="vision-panel">
      <div className="vision-card">
        <div className="section-label">Vision Smoke Test</div>
        <div className="vision-note">
          Ảnh sẽ được nén về JPEG, cạnh dài tối đa 1024 px và khoảng 512 KB trước khi gửi.
        </div>

        <form className="vision-form" onSubmit={handleSubmit}>
          <label className="vision-file-picker">
            <span>Chọn ảnh để test</span>
            <input type="file" accept="image/*" onChange={handleFileChange} disabled={loading} />
          </label>

          <textarea
            rows={3}
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            placeholder="Nhập prompt cho model vision..."
            disabled={loading}
          />

          <button type="submit" disabled={loading || !preparedImage || !prompt.trim()}>
            {loading ? "Đang phân tích..." : "Gửi ảnh lên model"}
          </button>
        </form>
      </div>

      <div className="vision-card">
        <div className="section-label">Preview</div>
        {preparedImage ? (
          <>
            <div className="vision-image-frame">
              <img src={preparedImage.dataUrl} alt="Prepared preview" className="vision-image" />
            </div>
            <div className="vision-meta">
              <div>Tệp: {fileName}</div>
              <div>
                Kích thước gốc: {preparedImage.originalWidth} x {preparedImage.originalHeight}
              </div>
              <div>
                Kích thước gửi đi: {preparedImage.width} x {preparedImage.height}
              </div>
              <div>Dung lượng ước tính: {formatBytes(preparedImage.bytes)}</div>
            </div>
          </>
        ) : (
          <div className="vision-empty">Chưa có ảnh nào được chọn.</div>
        )}
      </div>

      <div className="vision-card">
        <div className="section-label">Kết quả</div>
        {error ? <div className="vision-error">{error}</div> : null}
        {model ? <div className="vision-model">Model: {model}</div> : null}
        {answer ? <div className="message-content">{answer}</div> : <div className="vision-empty">Chưa có phản hồi.</div>}
      </div>
    </div>
  );
}

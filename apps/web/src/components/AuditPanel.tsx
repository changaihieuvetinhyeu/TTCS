import { useEffect, useState } from "react";
import { fetchChatAuditTurns, scoreChatAuditTurn } from "../lib/api";
import type { ChatAuditRatingStatus, ChatAuditTurn } from "../lib/types";

const LIMIT = 20;

function formatTime(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("vi-VN");
}

function shortSession(value: string) {
  return value.length > 12 ? `${value.slice(0, 12)}...` : value;
}

function formatScore(value?: number | null) {
  return typeof value === "number" ? value.toFixed(1) : "Chưa chấm";
}

function isValidScore(value: number) {
  return value >= 1 && value <= 5 && Math.abs(value * 10 - Math.round(value * 10)) < 1e-9;
}

export default function AuditPanel() {
  const [items, setItems] = useState<ChatAuditTurn[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [ratingStatus, setRatingStatus] = useState<ChatAuditRatingStatus | "">("");
  const [sessionId, setSessionId] = useState("");
  const [sessionFilter, setSessionFilter] = useState("");
  const [notesById, setNotesById] = useState<Record<number, string>>({});
  const [scoresById, setScoresById] = useState<Record<number, string>>({});
  const [loading, setLoading] = useState(false);
  const [savingId, setSavingId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load(nextOffset = offset) {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchChatAuditTurns({
        limit: LIMIT,
        offset: nextOffset,
        ratingStatus,
        sessionId: sessionFilter,
      });
      setItems(data.items);
      setTotal(data.total);
      setOffset(data.offset);
      const notes: Record<number, string> = {};
      const scores: Record<number, string> = {};
      for (const item of data.items) {
        notes[item.assistant_message_id] = item.notes ?? "";
        scores[item.assistant_message_id] =
          typeof item.score === "number" ? item.score.toFixed(1) : "3.0";
      }
      setNotesById(notes);
      setScoresById(scores);
    } catch (err: any) {
      setError(err.message ?? "Không tải được dữ liệu audit.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load(0);
  }, [ratingStatus, sessionFilter]);

  async function saveScore(item: ChatAuditTurn, nextScore?: number) {
    const parsedScore = nextScore ?? Number(scoresById[item.assistant_message_id]);
    if (!isValidScore(parsedScore)) {
      setError("Điểm phải nằm trong khoảng 1.0-5.0 và chỉ được tăng theo bước 0.1.");
      return;
    }

    setSavingId(item.assistant_message_id);
    setError(null);
    try {
      const result = await scoreChatAuditTurn({
        assistantMessageId: item.assistant_message_id,
        score: Number(parsedScore.toFixed(1)),
        notes: notesById[item.assistant_message_id],
      });
      setItems((prev) =>
        prev.map((row) =>
          row.assistant_message_id === item.assistant_message_id
            ? {
                ...row,
                score: result.score,
                notes: result.notes ?? null,
                score_updated_at: result.updated_at ?? null,
              }
            : row,
        ),
      );
      setScoresById((prev) => ({
        ...prev,
        [item.assistant_message_id]: result.score.toFixed(1),
      }));
    } catch (err: any) {
      setError(err.message ?? "Không lưu được điểm.");
    } finally {
      setSavingId(null);
    }
  }

  function applySessionFilter() {
    setSessionFilter(sessionId.trim());
  }

  function clearFilters() {
    setRatingStatus("");
    setSessionId("");
    setSessionFilter("");
    setOffset(0);
  }

  const canPrev = offset > 0;
  const canNext = offset + LIMIT < total;

  return (
    <div className="audit-panel">
      <div className="audit-card audit-overview">
        <div>
          <div className="section-label">Audit / RLHF</div>
          <div className="audit-note">
            Xem lại cặp câu hỏi - câu trả lời đã archive trong PostgreSQL. Xóa cuộc trò chuyện chỉ xóa Redis, không xóa dữ liệu ở đây.
          </div>
        </div>
        <button type="button" className="audit-refresh-button" onClick={() => load(offset)} disabled={loading}>
          {loading ? "Đang tải..." : "Tải lại"}
        </button>
      </div>

      <div className="audit-card audit-filters">
        <label>
          <span>Trạng thái chấm</span>
          <select
            value={ratingStatus}
            onChange={(event) => setRatingStatus(event.target.value as ChatAuditRatingStatus | "")}
          >
            <option value="">Tất cả</option>
            <option value="unrated">Chưa chấm</option>
            <option value="rated">Đã chấm</option>
          </select>
        </label>
        <label>
          <span>Session ID</span>
          <input
            value={sessionId}
            onChange={(event) => setSessionId(event.target.value)}
            placeholder="Dán session_id nếu cần lọc"
          />
        </label>
        <button type="button" onClick={applySessionFilter} disabled={loading}>
          Lọc session
        </button>
        <button type="button" className="audit-secondary-button" onClick={clearFilters} disabled={loading}>
          Xóa lọc
        </button>
      </div>

      {error ? <div className="audit-error">{error}</div> : null}

      <div className="audit-summary">
        Tổng: <strong>{total}</strong> lượt · Đang xem {total ? offset + 1 : 0}-{Math.min(offset + LIMIT, total)}
      </div>

      <div className="audit-list">
        {items.map((item) => (
          <article className="audit-turn-card" key={item.assistant_message_id}>
            <div className="audit-turn-header">
              <div>
                <div className="audit-session">Session {shortSession(item.session_id)}</div>
                <div className="audit-time">{formatTime(item.question_created_at)}</div>
              </div>
              <div className={`audit-score ${typeof item.score === "number" ? "rated" : "unrated"}`}>
                {formatScore(item.score)}
              </div>
            </div>

            <div className="audit-qa-grid">
              <section>
                <div className="audit-field-title">Question</div>
                <div className="audit-text">{item.question}</div>
              </section>
              <section>
                <div className="audit-field-title">Answer</div>
                <div className="audit-text">{item.answer}</div>
              </section>
            </div>

            <details className="audit-details">
              <summary>Retrieval / citations</summary>
              <pre>{JSON.stringify({ citations: item.citations, retrieval_meta: item.retrieval_meta }, null, 2)}</pre>
            </details>

            <label className="audit-notes">
              <span>Ghi chú đánh giá</span>
              <textarea
                rows={2}
                value={notesById[item.assistant_message_id] ?? ""}
                onChange={(event) =>
                  setNotesById((prev) => ({
                    ...prev,
                    [item.assistant_message_id]: event.target.value,
                  }))
                }
                placeholder="Ví dụ: sai nguồn, trả lời thiếu, hallucination, citation tốt..."
              />
            </label>

            <div className="audit-actions">
              <label className="audit-score-input">
                <span>Điểm sao</span>
                <input
                  type="number"
                  min="1"
                  max="5"
                  step="0.1"
                  value={scoresById[item.assistant_message_id] ?? "3.0"}
                  onChange={(event) =>
                    setScoresById((prev) => ({
                      ...prev,
                      [item.assistant_message_id]: event.target.value,
                    }))
                  }
                />
              </label>
              <button
                type="button"
                onClick={() => saveScore(item)}
                disabled={savingId === item.assistant_message_id}
              >
                Lưu điểm
              </button>
              {[1, 2, 3, 4, 5].map((value) => (
                <button
                  type="button"
                  key={value}
                  className={item.score === value ? "active" : ""}
                  onClick={() => saveScore(item, value)}
                  disabled={savingId === item.assistant_message_id}
                >
                  {value} sao
                </button>
              ))}
            </div>
          </article>
        ))}
      </div>

      {!loading && !items.length ? <div className="audit-empty">Chưa có dữ liệu audit phù hợp bộ lọc.</div> : null}

      <div className="audit-pagination">
        <button type="button" disabled={!canPrev || loading} onClick={() => load(Math.max(0, offset - LIMIT))}>
          Trang trước
        </button>
        <button type="button" disabled={!canNext || loading} onClick={() => load(offset + LIMIT)}>
          Trang sau
        </button>
      </div>
    </div>
  );
}

import { useEffect, useMemo, useState } from 'react'
import { buildVoiceInstruct, testTTS } from '../services/llmService'

const SAMPLE_TEXT = 'Bệnh nhân uống 1/2 viên thuốc lúc 7h sáng, HA 120/80 mmHg. [S1]'

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function base64ToObjectUrl(base64, contentType) {
  const byteChars = atob(base64)
  const bytes = new Uint8Array(byteChars.length)
  for (let i = 0; i < byteChars.length; i += 1) {
    bytes[i] = byteChars.charCodeAt(i)
  }
  return URL.createObjectURL(new Blob([bytes], { type: contentType }))
}

function getDefaultVoiceSettings(config) {
  return {
    gender: config?.voice_options?.gender?.[0]?.value ?? 'female',
    age: config?.voice_options?.age?.[0]?.value ?? 'young adult',
    pitch: config?.voice_options?.pitch?.[1]?.value ?? 'moderate pitch',
    style: config?.voice_options?.style?.[0]?.value ?? '',
  }
}

export default function TTSTester({ config, settings }) {
  const [text, setText] = useState(SAMPLE_TEXT)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)
  const [audioUrl, setAudioUrl] = useState(null)
  const [voiceSettingsOverride, setVoiceSettingsOverride] = useState(null)

  const available = Boolean(config?.enabled)
  const baseVoiceSettings = useMemo(
    () => settings ?? getDefaultVoiceSettings(config),
    [config, settings]
  )
  const voiceSettings = voiceSettingsOverride ?? baseVoiceSettings
  const voiceInstruct = useMemo(() => {
    if (voiceSettings) return buildVoiceInstruct(voiceSettings)
    return config?.default_voice_instruct ?? 'female, young adult, moderate pitch'
  }, [config?.default_voice_instruct, voiceSettings])

  useEffect(() => {
    return () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl)
    }
  }, [audioUrl])

  function updateVoice(field) {
    return (e) =>
      setVoiceSettingsOverride((prev) => ({
        ...(prev ?? voiceSettings),
        [field]: e.target.value,
      }))
  }

  async function handleSubmit(e) {
    e.preventDefault()
    const trimmed = text.trim()
    if (!trimmed || loading || !available) return

    setLoading(true)
    setError(null)
    setResult(null)
    setAudioUrl(prev => {
      if (prev) URL.revokeObjectURL(prev)
      return null
    })

    try {
      const nextResult = await testTTS({ text: trimmed, voiceInstruct, language: config?.language ?? 'vi' })
      setResult(nextResult)
      setAudioUrl(base64ToObjectUrl(nextResult.audio_base64, nextResult.content_type))
    } catch (err) {
      setError(err?.message ?? 'Không gọi được T2S test.')
    } finally {
      setLoading(false)
    }
  }

  const s = styles

  return (
    <div style={s.page}>
      {/* Header row */}
      <div style={s.headerRow}>
        <div>
          <h1 style={s.title}>T2S Test</h1>
          <div style={s.voiceProfileLine}>
            Voice profile:{' '}
            <code style={s.code}>{voiceInstruct}</code>
          </div>
        </div>
        <div style={s.statusBadge}>
          <span style={{ ...s.statusDot, background: available ? '#22c55e' : '#ef4444' }} />
          <span style={s.statusText}>{available ? 'TTS ready' : 'TTS off'}</span>
        </div>
      </div>

      {/* Main card */}
      <form style={s.card} onSubmit={handleSubmit}>
        {/* Voice selector section */}
        <div style={s.section}>
          <div style={s.sectionHeader}>
            <div>
              <div style={s.sectionTitle}>Tùy chỉnh giọng</div>
              <div style={s.sectionSub}>Các lựa chọn này chỉ áp dụng cho lần test T2S trong màn này.</div>
            </div>
            <button
              type="button"
              style={s.resetBtn}
              onClick={() => setVoiceSettingsOverride(null)}
              disabled={loading}
            >
              ↺ Khôi phục
            </button>
          </div>

          <div style={s.grid4}>
            {[
              { field: 'gender', label: 'Giới tính', options: config?.voice_options?.gender ?? [] },
              { field: 'age',    label: 'Độ tuổi',   options: config?.voice_options?.age ?? [] },
              { field: 'pitch',  label: 'Tông giọng', options: config?.voice_options?.pitch ?? [] },
              { field: 'style',  label: 'Kiểu nói',   options: config?.voice_options?.style ?? [] },
            ].map(({ field, label, options }) => (
              <div key={field} style={s.fieldCol}>
                <label style={s.fieldLabel}>{label}</label>
                <div className="select-wrapper">
                  <select
                    value={voiceSettings[field]}
                    onChange={updateVoice(field)}
                    disabled={!available || loading}
                    style={s.select}
                  >
                    {options.map(opt => (
                      <option key={opt.value || 'normal'} value={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Text input section */}
        <div style={s.section}>
          <label style={s.sectionTitle}>Text input</label>
          <textarea
            value={text}
            onChange={e => setText(e.target.value)}
            rows={7}
            maxLength={12000}
            disabled={loading}
            style={s.textarea}
          />
          <div style={s.textareaFooter}>
            <span style={s.charCount}>{text.length.toLocaleString('vi-VN')} / 12.000 ký tự</span>
            <button
              type="button"
              style={s.sampleBtn}
              onClick={() => setText(SAMPLE_TEXT)}
              disabled={loading}
            >
              ↺ Mẫu
            </button>
          </div>
        </div>

        {/* Submit + audio row */}
        <div style={s.submitRow}>
          <button
            type="submit"
            disabled={loading || !available || !text.trim()}
            style={{ ...s.submitBtn, opacity: (loading || !available || !text.trim()) ? 0.5 : 1 }}
          >
            {loading ? '⏳ Đang tổng hợp...' : '🎙 Tổng hợp audio'}
          </button>
          {audioUrl ? (
            <audio style={s.audio} src={audioUrl} controls preload="metadata" />
          ) : (
            <span style={s.audioPlaceholder}>Audio sẽ xuất hiện sau khi tổng hợp.</span>
          )}
        </div>
      </form>

      {/* Error */}
      {error && (
        <div style={s.errorBox}>{error}</div>
      )}

      {/* Result */}
      {result && (
        <div style={s.resultGrid}>
          <div style={s.card}>
            <div style={{ marginBottom: 12 }}>
              <div style={s.sectionTitle}>Normalized text</div>
              <pre style={s.pre}>{result.normalized_text}</pre>
            </div>
            <div>
              <div style={s.sectionTitle}>Synthesis text</div>
              <pre style={s.pre}>{result.synthesis_text}</pre>
            </div>
          </div>

          <div style={s.card}>
            <div style={s.sectionTitle}>Metadata</div>
            <table style={s.metaTable}>
              <tbody>
                {[
                  ['Type',    result.content_type],
                  ['Size',    formatBytes(result.audio_bytes)],
                  ['Latency', `${result.latency_ms.toLocaleString('vi-VN')} ms`],
                  ['Lang',    result.language],
                ].map(([k, v]) => (
                  <tr key={k}>
                    <td style={s.metaKey}>{k}</td>
                    <td style={s.metaVal}>{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

const styles = {
  page: {
    width: '100%',
    maxWidth: 860,
    margin: '0 auto',
    padding: '24px 0 40px',
    display: 'flex',
    flexDirection: 'column',
    gap: 20,
  },
  headerRow: {
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: 12,
  },
  title: {
    fontSize: '1.5rem',
    fontWeight: 700,
    color: 'var(--text-primary)',
    margin: 0,
  },
  voiceProfileLine: {
    marginTop: 6,
    fontSize: '0.8rem',
    color: 'var(--text-secondary)',
  },
  code: {
    fontFamily: 'monospace',
    fontSize: '0.78rem',
    background: 'var(--bg-input)',
    color: 'var(--text-primary)',
    padding: '2px 8px',
    borderRadius: 6,
    border: '1px solid var(--border-color)',
  },
  statusBadge: {
    display: 'flex',
    alignItems: 'center',
    gap: 7,
  },
  statusDot: {
    width: 10,
    height: 10,
    borderRadius: '50%',
    flexShrink: 0,
  },
  statusText: {
    fontSize: '0.85rem',
    color: 'var(--text-secondary)',
  },
  card: {
    background: 'var(--bg-sidebar)',
    border: '1px solid var(--border-color)',
    borderRadius: 16,
    overflow: 'hidden',
    boxShadow: 'var(--shadow-sm)',
  },
  section: {
    padding: '18px 20px',
    borderBottom: '1px solid var(--border-color)',
  },
  sectionHeader: {
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
    marginBottom: 14,
  },
  sectionTitle: {
    fontSize: '0.875rem',
    fontWeight: 600,
    color: 'var(--text-primary)',
    marginBottom: 4,
  },
  sectionSub: {
    fontSize: '0.75rem',
    color: 'var(--text-secondary)',
  },
  resetBtn: {
    background: 'none',
    border: '1px solid var(--border-color)',
    borderRadius: 20,
    padding: '5px 12px',
    fontSize: '0.78rem',
    fontWeight: 600,
    color: 'var(--primary-color)',
    cursor: 'pointer',
  },
  grid4: {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
    gap: 12,
  },
  fieldCol: {
    display: 'flex',
    flexDirection: 'column',
    gap: 6,
  },
  fieldLabel: {
    fontSize: '0.78rem',
    fontWeight: 600,
    color: 'var(--text-primary)',
  },
  select: {
    width: '100%',
    padding: '9px 12px',
    borderRadius: 10,
    background: 'var(--bg-input)',
    border: '1px solid var(--border-color)',
    color: 'var(--text-primary)',
    fontSize: '0.875rem',
    appearance: 'none',
  },
  textarea: {
    width: '100%',
    padding: '12px 14px',
    borderRadius: 10,
    background: 'var(--bg-input)',
    border: '1px solid var(--border-color)',
    color: 'var(--text-primary)',
    fontSize: '0.9rem',
    lineHeight: 1.6,
    resize: 'vertical',
    minHeight: 160,
    boxSizing: 'border-box',
    fontFamily: 'inherit',
    marginTop: 8,
  },
  textareaFooter: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: 8,
    fontSize: '0.75rem',
    color: 'var(--text-secondary)',
  },
  charCount: {
    color: 'var(--text-secondary)',
  },
  sampleBtn: {
    background: 'none',
    border: 'none',
    padding: '3px 8px',
    fontSize: '0.75rem',
    color: 'var(--primary-color)',
    cursor: 'pointer',
    borderRadius: 6,
  },
  submitRow: {
    padding: '16px 20px',
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 14,
  },
  submitBtn: {
    background: 'var(--primary-color)',
    color: '#fff',
    border: 'none',
    borderRadius: 20,
    padding: '10px 22px',
    fontSize: '0.875rem',
    fontWeight: 600,
    cursor: 'pointer',
    flexShrink: 0,
    transition: 'opacity 0.2s',
  },
  audio: {
    flex: 1,
    minWidth: 0,
    height: 36,
  },
  audioPlaceholder: {
    fontSize: '0.85rem',
    color: 'var(--text-secondary)',
  },
  errorBox: {
    borderRadius: 12,
    border: '1px solid rgba(239,68,68,0.4)',
    background: 'rgba(239,68,68,0.08)',
    color: '#dc2626',
    padding: '12px 16px',
    fontSize: '0.875rem',
  },
  resultGrid: {
    display: 'grid',
    gridTemplateColumns: 'minmax(0,1fr) 260px',
    gap: 16,
  },
  pre: {
    background: 'var(--bg-input)',
    border: '1px solid var(--border-color)',
    borderRadius: 10,
    padding: '12px 14px',
    fontSize: '0.85rem',
    lineHeight: 1.6,
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
    margin: '8px 0 0',
    color: 'var(--text-primary)',
    fontFamily: 'inherit',
  },
  metaTable: {
    width: '100%',
    borderCollapse: 'collapse',
    marginTop: 12,
    fontSize: '0.875rem',
  },
  metaKey: {
    color: 'var(--text-secondary)',
    padding: '5px 0',
    verticalAlign: 'top',
    whiteSpace: 'nowrap',
    paddingRight: 16,
  },
  metaVal: {
    color: 'var(--text-primary)',
    padding: '5px 0',
    textAlign: 'right',
    wordBreak: 'break-all',
  },
}

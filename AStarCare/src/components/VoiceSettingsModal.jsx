import { X, ChevronDown, Volume2, Save } from 'lucide-react'

const FALLBACK_OPTIONS = {
  gender: [
    { value: 'female', label: 'Nữ' },
    { value: 'male', label: 'Nam' },
  ],
  age: [
    { value: 'young adult', label: 'Trẻ' },
    { value: 'middle-aged', label: 'Trung niên' },
    { value: 'elderly', label: 'Lớn tuổi' },
  ],
  pitch: [
    { value: 'low pitch', label: 'Trầm' },
    { value: 'moderate pitch', label: 'Vừa' },
    { value: 'high pitch', label: 'Cao' },
  ],
  style: [
    { value: '', label: 'Bình thường' },
    { value: 'whisper', label: 'Thì thầm' },
  ],
}

const optionLabel = (options, value) => {
  return options.find(option => option.value === value)?.label ?? value
}

function VoiceSettingsModal({
  onClose,
  config,
  available = false,
  enabled = false,
  settings,
  onToggleEnabled,
  onChange,
}) {
  const options = config?.voice_options || FALLBACK_OPTIONS
  const currentSettings = settings || {
    gender: options.gender?.[0]?.value || 'female',
    age: options.age?.[0]?.value || 'young adult',
    pitch: options.pitch?.[1]?.value || 'moderate pitch',
    style: options.style?.[0]?.value || '',
  }
  const controlsEnabled = available && enabled

  const update = (field) => (event) => {
    onChange({
      ...currentSettings,
      [field]: event.target.value,
    })
  }

  const profileLabel = [
    optionLabel(options.gender || [], currentSettings.gender),
    optionLabel(options.age || [], currentSettings.age),
    optionLabel(options.pitch || [], currentSettings.pitch),
    optionLabel(options.style || [], currentSettings.style),
  ].filter(Boolean).join(' · ')

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '450px' }}>
        <button className="modal-close" onClick={onClose}>
          <X size={20} />
        </button>

        <div className="voice-settings-header">
          <h2 className="voice-settings-title">Cài đặt giọng đọc</h2>
          <p className="voice-settings-subtitle">Điều chỉnh cấu hình Text-to-Speech</p>
        </div>

        <div className="setting-row">
          <div className="setting-info">
            <h4>Text-to-Speech</h4>
            <p>Tinh chỉnh giọng đọc cho phản hồi của chatbot. Cấu hình này chỉ áp dụng cho tiếng Việt.</p>
          </div>

          <label className="switch">
            <input
              type="checkbox"
              checked={enabled}
              disabled={!available}
              onChange={() => onToggleEnabled(!enabled)}
            />
            <span className="slider"></span>
          </label>
        </div>

        {!available && (
          <div style={{ marginBottom: 14, color: '#dc2626', fontSize: '0.85rem', fontWeight: 500 }}>
            Backend TTS hiện chưa sẵn sàng.
          </div>
        )}

        <div className="setting-grid" style={{ opacity: controlsEnabled ? 1 : 0.5, pointerEvents: controlsEnabled ? 'auto' : 'none' }}>
          <div className="setting-field">
            <label>Giới tính</label>
            <div className="select-wrapper">
              <select value={currentSettings.gender} onChange={update('gender')}>
                {(options.gender || []).map(option => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              <ChevronDown size={16} className="select-icon" />
            </div>
          </div>

          <div className="setting-field">
            <label>Độ tuổi</label>
            <div className="select-wrapper">
              <select value={currentSettings.age} onChange={update('age')}>
                {(options.age || []).map(option => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              <ChevronDown size={16} className="select-icon" />
            </div>
          </div>

          <div className="setting-field">
            <label>Tông giọng</label>
            <div className="select-wrapper">
              <select value={currentSettings.pitch} onChange={update('pitch')}>
                {(options.pitch || []).map(option => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              <ChevronDown size={16} className="select-icon" />
            </div>
          </div>

          <div className="setting-field">
            <label>Kiểu nói</label>
            <div className="select-wrapper">
              <select value={currentSettings.style} onChange={update('style')}>
                {(options.style || []).map(option => (
                  <option key={option.value || 'normal'} value={option.value}>{option.label}</option>
                ))}
              </select>
              <ChevronDown size={16} className="select-icon" />
            </div>
          </div>
        </div>

        <div className="voice-profile-card">
          <div className="voice-profile-icon">
            <Volume2 size={18} />
          </div>
          <div className="voice-profile-info">
            <span className="voice-profile-label">Voice Profile</span>
            <span className="voice-profile-value">{profileLabel}</span>
          </div>
        </div>

        <button className="save-settings-btn" onClick={onClose}>
          <Save size={16} />
          Lưu cài đặt
        </button>
      </div>
    </div>
  )
}

export default VoiceSettingsModal

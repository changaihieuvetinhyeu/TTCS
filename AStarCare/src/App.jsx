import { useState, useEffect, useMemo } from 'react'
import Sidebar from './components/Sidebar'
import MainChat from './components/MainChat'
import TTSTester from './components/TTSTester'
import HelpModal from './components/HelpModal'
import VoiceSettingsModal from './components/VoiceSettingsModal'
import {
  clearChatHistory,
  DEFAULT_TTS_SETTINGS,
  buildVoiceInstruct,
  fetchHealth,
  fetchTTSConfig,
  fileToDataUrl,
  generateBotResponse,
} from './services/llmService'
import { fetchSpringProfile, getSpringRoleLabel, springLogout } from './services/springAuth'

const SESSIONS_KEY = 'astarcare_clinic_sessions_v1'
const TTS_ENABLED_KEY = 'astarcare_tts_enabled_v1'
const TTS_SETTINGS_KEY = 'astarcare_tts_settings_v1'
const MAX_PERSISTED_SESSIONS = 12
const MAX_PERSISTED_MESSAGES_PER_SESSION = 40
const GRAFANA_DASHBOARD_URL = import.meta.env.VITE_GRAFANA_URL?.trim()
  || 'http://localhost:3001/d/clinic-docker-containers/clinic-docker-containers'
const GUEST_USER = {
  id: null,
  username: 'Khách',
  role: 'GUEST',
  roleLabel: 'Khách',
  isLoggedIn: false,
}

const makeId = (prefix) => `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`

const makeTitle = (text) => {
  const clean = (text || '').replace(/\s+/g, ' ').trim()
  if (!clean) return 'Cuộc trò chuyện có ảnh'
  return clean.length > 46 ? `${clean.slice(0, 46)}...` : clean
}

const createSession = () => {
  const now = new Date().toISOString()
  return {
    id: makeId('session'),
    title: 'Cuộc trò chuyện mới',
    messages: [],
    created_at: now,
    updated_at: now,
  }
}

const sortSessions = (items) => (
  [...items].sort((left, right) => Date.parse(right.updated_at || right.created_at || 0) - Date.parse(left.updated_at || left.created_at || 0))
)

const safeJsonParse = (value, fallback) => {
  try {
    return value ? JSON.parse(value) : fallback
  } catch {
    return fallback
  }
}

const toPersistableTTS = (tts) => {
  if (!tts || typeof tts !== 'object') return null

  const {
    audio_base64,
    normalized_text,
    synthesis_text,
    input_text,
    ...rest
  } = tts

  return {
    ...rest,
    has_audio: Boolean(audio_base64),
    normalized_text: normalized_text || null,
    synthesis_text: synthesis_text || null,
    input_text: input_text || null,
  }
}

const toPersistableMessage = (message) => ({
  id: message?.id,
  sender: message?.sender,
  text: message?.text || '',
  is_error: Boolean(message?.is_error),
  created_at: message?.created_at || new Date().toISOString(),
  _loading: false,
  feedback: message?.feedback || null,
  isHelpful: Boolean(message?.isHelpful),
  isUseless: Boolean(message?.isUseless),
  citations: Array.isArray(message?.citations) ? message.citations : [],
  tts: toPersistableTTS(message?.tts),
  image_urls: [],
})

const toPersistableSession = (session) => ({
  id: session?.id,
  title: session?.title || 'Cuộc trò chuyện mới',
  created_at: session?.created_at || new Date().toISOString(),
  updated_at: session?.updated_at || session?.created_at || new Date().toISOString(),
  messages: Array.isArray(session?.messages)
    ? session.messages.slice(-MAX_PERSISTED_MESSAGES_PER_SESSION).map(toPersistableMessage)
    : [],
})

const buildPersistedSessionsPayload = (sessions, sessionLimit = MAX_PERSISTED_SESSIONS, messageLimit = MAX_PERSISTED_MESSAGES_PER_SESSION) => (
  sortSessions(sessions)
    .slice(0, sessionLimit)
    .map(session => ({
      ...toPersistableSession(session),
      messages: Array.isArray(session?.messages)
        ? session.messages.slice(-messageLimit).map(toPersistableMessage)
        : [],
    }))
)

const persistSessionsSafely = (sessions) => {
  if (typeof window === 'undefined') return

  const attempts = [
    { sessionLimit: MAX_PERSISTED_SESSIONS, messageLimit: MAX_PERSISTED_MESSAGES_PER_SESSION },
    { sessionLimit: 8, messageLimit: 24 },
    { sessionLimit: 5, messageLimit: 12 },
    { sessionLimit: 3, messageLimit: 8 },
  ]

  for (const attempt of attempts) {
    try {
      const payload = buildPersistedSessionsPayload(sessions, attempt.sessionLimit, attempt.messageLimit)
      window.localStorage.setItem(SESSIONS_KEY, JSON.stringify(payload))
      return
    } catch (error) {
      if (!(error instanceof DOMException) || error.name !== 'QuotaExceededError') {
        throw error
      }
    }
  }

  try {
    const smallestPayload = buildPersistedSessionsPayload(sessions, 1, 4)
    window.localStorage.setItem(SESSIONS_KEY, JSON.stringify(smallestPayload))
  } catch (error) {
    if (error instanceof DOMException && error.name === 'QuotaExceededError') {
      console.warn('LocalStorage quota exceeded. Clearing stored sessions fallback.', error)
      window.localStorage.removeItem(SESSIONS_KEY)
      return
    }
    throw error
  }
}

const getDefaultTTSSettings = (config) => ({
  gender: config?.voice_options?.gender?.[0]?.value ?? DEFAULT_TTS_SETTINGS.gender,
  age: config?.voice_options?.age?.[0]?.value ?? DEFAULT_TTS_SETTINGS.age,
  pitch: config?.voice_options?.pitch?.[1]?.value ?? DEFAULT_TTS_SETTINGS.pitch,
  style: config?.voice_options?.style?.[0]?.value ?? DEFAULT_TTS_SETTINGS.style,
})

const sanitizeIdentitySegment = (value) => (
  String(value || '')
    .trim()
    .toLowerCase()
    .replace(/\s+/g, '_')
    .replace(/[^a-z0-9:_-]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^[:_-]+|[:_-]+$/g, '')
)

const buildIdentityId = (user, sessionId) => {
  const safeSessionId = sanitizeIdentitySegment(sessionId) || 'anonymous'
  if (!user?.isLoggedIn) {
    return `guest_session:${safeSessionId}`
  }

  const rolePrefix = sanitizeIdentitySegment(user?.role) || 'user'
  if (user?.id !== null && user?.id !== undefined) {
    return `${rolePrefix}:${user.id}`
  }

  const safeUsername = sanitizeIdentitySegment(user?.username) || safeSessionId
  return `${rolePrefix}:${safeUsername}`
}

const normalizeSpringUser = (profile) => {
  if (!profile) return GUEST_USER

  const username = profile.fullName?.trim() || profile.email?.trim() || 'Người dùng'
  const role = String(profile.role || 'GUEST').toUpperCase()
  const id = Number.isFinite(Number(profile.id)) ? Number(profile.id) : null

  return {
    id,
    username,
    role,
    roleLabel: getSpringRoleLabel(role),
    isLoggedIn: true,
  }
}

const loadStoredSessions = () => {
  if (typeof window === 'undefined') return [createSession()]

  const storedSessions = safeJsonParse(window.localStorage.getItem(SESSIONS_KEY), [])
    .filter(session => session?.id)
    .map(session => ({
      ...session,
      title: session.title || 'Cuộc trò chuyện mới',
      messages: Array.isArray(session.messages)
        ? session.messages.map(message => ({
          ...message,
          text: message?._loading && (message?.text || '').trim() === '...'
            ? 'Phiên trước đã bị gián đoạn. Vui lòng gửi lại nếu cần.'
            : (message?.text || ''),
          is_error: Boolean(message?.is_error || message?._loading),
          _loading: false,
          image_urls: Array.isArray(message?.image_urls) ? message.image_urls : [],
          citations: Array.isArray(message?.citations) ? message.citations : [],
          tts: message?.tts && typeof message.tts === 'object' ? message.tts : null,
        }))
        : [],
      created_at: session.created_at || new Date().toISOString(),
      updated_at: session.updated_at || session.created_at || new Date().toISOString(),
    }))

  return storedSessions.length > 0 ? sortSessions(storedSessions) : [createSession()]
}

const loadStoredTTSEnabled = () => {
  if (typeof window === 'undefined') return null
  const storedEnabled = window.localStorage.getItem(TTS_ENABLED_KEY)
  return storedEnabled === null ? null : storedEnabled === 'true'
}

const loadStoredTTSSettings = () => {
  if (typeof window === 'undefined') return null
  return safeJsonParse(window.localStorage.getItem(TTS_SETTINGS_KEY), null)
}

function App() {
  const [isDarkMode, setIsDarkMode] = useState(false)
  const [showHelp, setShowHelp] = useState(false)
  const [showSettings, setShowSettings] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [apiError, setApiError] = useState(null)
  const [isConnecting, setIsConnecting] = useState(true)

  const [sessions, setSessions] = useState(loadStoredSessions)
  const [activeSessionId, setActiveSessionId] = useState(null)
  const [user, setUser] = useState(GUEST_USER)

  const [ttsConfig, setTTSConfig] = useState(null)
  const [ttsUserEnabled, setTTSUserEnabled] = useState(loadStoredTTSEnabled)
  const [ttsSettings, setTTSSettings] = useState(loadStoredTTSSettings)
  const [activeView, setActiveView] = useState('chat')

  const activeSession = useMemo(
    () => sessions.find(session => session.id === activeSessionId) ?? sessions[0] ?? null,
    [sessions, activeSessionId]
  )
  const currentSessionId = activeSession?.id ?? null
  const ttsAvailable = Boolean(ttsConfig?.enabled)
  const effectiveTTSSettings = ttsSettings || DEFAULT_TTS_SETTINGS
  const ttsActive = ttsAvailable && ttsUserEnabled === true

  const checkBackend = async () => {
    setIsConnecting(true)
    setApiError(null)
    try {
      await fetchHealth()
    } catch (err) {
      setApiError(err?.message || 'Không thể kết nối đến backend Clinic AI')
    } finally {
      setIsConnecting(false)
    }
  }

  useEffect(() => {
    let cancelled = false

    fetchHealth()
      .then(() => {
        if (!cancelled) setApiError(null)
      })
      .catch(err => {
        if (!cancelled) setApiError(err?.message || 'Không thể kết nối đến backend Clinic AI')
      })
      .finally(() => {
        if (!cancelled) setIsConnecting(false)
      })

    fetchTTSConfig()
      .then(config => {
        if (cancelled) return
        const storedEnabled = window.localStorage.getItem(TTS_ENABLED_KEY)
        const storedSettings = window.localStorage.getItem(TTS_SETTINGS_KEY)
        setTTSConfig(config)
        if (storedSettings === null) setTTSSettings(getDefaultTTSSettings(config))
        if (storedEnabled === null) setTTSUserEnabled(Boolean(config.enabled))
      })
      .catch(err => {
        if (cancelled) return
        console.warn('Cannot load TTS config:', err)
        setTTSConfig({ enabled: false, language: 'vi', voice_options: null })
      })

    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    let cancelled = false

    const syncSpringAuth = async () => {
      try {
        const profile = await fetchSpringProfile()
        if (!cancelled) setUser(normalizeSpringUser(profile))
      } catch {
        if (!cancelled) setUser(GUEST_USER)
      }
    }

    syncSpringAuth()
    window.addEventListener('focus', syncSpringAuth)

    return () => {
      cancelled = true
      window.removeEventListener('focus', syncSpringAuth)
    }
  }, [])

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', isDarkMode ? 'dark' : 'light')
  }, [isDarkMode])

  useEffect(() => {
    try {
      persistSessionsSafely(sessions)
    } catch (error) {
      console.error('Không thể lưu lịch sử hội thoại vào localStorage', error)
    }
  }, [sessions])

  useEffect(() => {
    if (ttsUserEnabled === null) return
    window.localStorage.setItem(TTS_ENABLED_KEY, String(ttsUserEnabled))
  }, [ttsUserEnabled])

  useEffect(() => {
    if (!ttsSettings) return
    window.localStorage.setItem(TTS_SETTINGS_KEY, JSON.stringify(ttsSettings))
  }, [ttsSettings])

  const toggleSidebar = () => {
    setSidebarOpen(!sidebarOpen)
  }

  const handleNewConsultation = () => {
    const newSession = createSession()
    setSessions(prev => sortSessions([newSession, ...prev]))
    setActiveSessionId(newSession.id)
  }

  const handleDeleteSession = async (sessionId) => {
    try {
      await clearChatHistory(sessionId, { purgeMemory: true })
    } catch (err) {
      window.alert(err?.message || 'Không thể xóa session trên backend')
      return
    }

    const remaining = sortSessions(sessions.filter(session => session.id !== sessionId))
    if (remaining.length === 0) {
      const newSession = createSession()
      setSessions([newSession])
      setActiveSessionId(newSession.id)
      return
    }

    setSessions(remaining)
    if (currentSessionId === sessionId) {
      setActiveSessionId(remaining[0].id)
    }
  }

  const handleLogout = async () => {
    try {
      await springLogout()
    } catch {
      // Local cleanup still runs when the Spring API is temporarily unavailable.
    }
    setUser(GUEST_USER)
    window.localStorage.removeItem(SESSIONS_KEY)
    const newSession = createSession()
    setSessions([newSession])
    setActiveSessionId(newSession.id)
  }

  const handleOpenGrafana = () => {
    window.open(GRAFANA_DASHBOARD_URL, '_blank', 'noopener,noreferrer')
  }

  const handleFeedback = (messageId, feedback) => {
    setSessions(prev => sortSessions(prev.map(session => ({
      ...session,
      messages: session.messages.map(message => {
        if (message.id !== messageId) return message
        return {
          ...message,
          feedback: feedback === 'liked' ? 'like' : feedback === 'disliked' ? 'dislike' : null,
          isHelpful: feedback === 'liked',
          isUseless: feedback === 'disliked',
        }
      }),
    }))))
  }

  const handleExportDpoFeedback = () => {
    const rows = sessions.flatMap(session => (
      session.messages
        .filter(message => message.sender === 'bot' && !message._loading && message.text?.trim())
        .map(message => ({
          response: message.text.trim(),
          feedback: message.feedback || (message.isHelpful ? 'like' : message.isUseless ? 'dislike' : null),
        }))
        .filter(row => row.feedback === 'like' || row.feedback === 'dislike')
    ))

    if (rows.length === 0) {
      window.alert('Chưa có phản hồi like/dislike nào để xuất.')
      return
    }

    const escapeCsv = (value) => `"${String(value ?? '').replace(/"/g, '""')}"`
    const csv = [
      'response,feedback',
      ...rows.map(row => [row.response, row.feedback].map(escapeCsv).join(',')),
    ].join('\n')
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `dpo-feedback-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.csv`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
  }

  const replaceBotMessage = (sessionId, botMessageId, nextMessage) => {
    setSessions(prev => sortSessions(prev.map(session => {
      if (session.id !== sessionId) return session
      return {
        ...session,
        updated_at: new Date().toISOString(),
        messages: session.messages.map(message =>
          message.id === botMessageId ? { ...message, ...nextMessage } : message
        ),
      }
    })))
  }

  const handleSendMessage = async (text, images = []) => {
    const cleanText = (text || '').trim()
    if (!currentSessionId || (!cleanText && images.length === 0)) return

    const sessionId = currentSessionId
    const imageDataUrls = await Promise.all(images.map(fileToDataUrl))
    const userMessage = {
      id: makeId('msg'),
      sender: 'user',
      text: cleanText,
      is_error: false,
      image_urls: imageDataUrls,
      created_at: new Date().toISOString(),
    }
    const botMessageId = makeId('msg')
    const loadingMessage = {
      id: botMessageId,
      sender: 'bot',
      text: '...',
      is_error: false,
      image_urls: [],
      _loading: true,
      created_at: new Date().toISOString(),
    }

    setSessions(prev => sortSessions(prev.map(session => {
      if (session.id !== sessionId) return session
      const hadMessages = session.messages.length > 0
      return {
        ...session,
        title: hadMessages ? session.title : makeTitle(cleanText),
        updated_at: new Date().toISOString(),
        messages: [...session.messages, userMessage, loadingMessage],
      }
    })))

    try {
      const response = await generateBotResponse(cleanText, imageDataUrls, {
        sessionId,
        identityId: buildIdentityId(user, sessionId),
        language: 'vi',
        ttsEnabled: ttsActive,
        ttsVoiceInstruct: ttsActive ? buildVoiceInstruct(effectiveTTSSettings) : undefined,
      })

      replaceBotMessage(sessionId, botMessageId, {
        text: response.answer || 'Xin lỗi, hệ thống chưa có phản hồi.',
        is_error: false,
        _loading: false,
        feedback: null,
        isHelpful: false,
        isUseless: false,
        citations: response.citations ?? [],
        tts: response.tts ?? null,
      })
    } catch (err) {
      console.error('Error sending message:', err)
      replaceBotMessage(sessionId, botMessageId, {
        text: err?.message || 'Gửi tin nhắn thất bại. Vui lòng thử lại.',
        is_error: true,
        _loading: false,
      })
    }
  }

  return (
    <div className="app-container">
      {isConnecting && (
        <div style={{
          position: 'fixed', top: 0, left: 0, right: 0, zIndex: 9999,
          background: 'linear-gradient(90deg, #1e3a5f, #2563eb)',
          color: '#fff', padding: '10px 20px',
          display: 'flex', alignItems: 'center', gap: '10px',
          fontSize: '0.88rem', fontWeight: 500, boxShadow: '0 2px 8px rgba(0,0,0,0.2)'
        }}>
          <span style={{ display: 'inline-block', width: 14, height: 14, border: '2px solid #fff',
            borderTopColor: 'transparent', borderRadius: '50%', animation: 'spin 0.8s linear infinite' }} />
          Đang kết nối đến backend Clinic AI...
        </div>
      )}
      {apiError && !isConnecting && (
        <div style={{
          position: 'fixed', top: 0, left: 0, right: 0, zIndex: 9999,
          background: '#dc2626', color: '#fff', padding: '10px 20px',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          fontSize: '0.88rem', fontWeight: 500, boxShadow: '0 2px 8px rgba(0,0,0,0.2)'
        }}>
          <span>{apiError}</span>
          <button
            onClick={checkBackend}
            style={{
              background: 'rgba(255,255,255,0.2)', border: '1px solid rgba(255,255,255,0.5)',
              color: '#fff', padding: '4px 14px', borderRadius: 6, cursor: 'pointer',
              fontSize: '0.82rem', fontWeight: 600
            }}
          >Thử lại</button>
        </div>
      )}

      {sidebarOpen && (
        <div className="mobile-overlay" onClick={() => setSidebarOpen(false)}></div>
      )}

      <Sidebar
        isDarkMode={isDarkMode}
        setIsDarkMode={setIsDarkMode}
        onOpenHelp={() => setShowHelp(true)}
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        onToggleSidebar={toggleSidebar}
        sessions={sessions}
        activeSessionId={currentSessionId}
        onSelectSession={(id) => { setActiveSessionId(id); setActiveView('chat') }}
        onNewConsultation={() => { handleNewConsultation(); setActiveView('chat') }}
        onDeleteSession={(id) => { void handleDeleteSession(id) }}
        user={user}
        onLogout={handleLogout}
        activeView={activeView}
        onSetActiveView={setActiveView}
      />
      {activeView === 'tts-test' ? (
        <div style={{
          flex: 1, overflowY: 'auto', padding: '0 24px',
          background: 'var(--bg-main)', minWidth: 0,
        }}>
          <TTSTester config={ttsConfig} settings={ttsSettings} />
        </div>
      ) : (
        <MainChat
          onOpenSettings={() => setShowSettings(true)}
          onToggleSidebar={toggleSidebar}
          activeSession={activeSession}
          onSendMessage={handleSendMessage}
          user={user}
          onLogout={handleLogout}
          onFeedback={handleFeedback}
          onOpenGrafana={handleOpenGrafana}
          onExportDpoFeedback={handleExportDpoFeedback}
          ttsEnabled={ttsActive}
          ttsSettings={effectiveTTSSettings}
          ttsLanguage={ttsConfig?.language ?? 'vi'}
        />
      )}

      {showHelp && <HelpModal onClose={() => setShowHelp(false)} />}
      {showSettings && (
        <VoiceSettingsModal
          onClose={() => setShowSettings(false)}
          config={ttsConfig}
          available={ttsAvailable}
          enabled={ttsActive}
          settings={effectiveTTSSettings}
          onToggleEnabled={setTTSUserEnabled}
          onChange={setTTSSettings}
        />
      )}

      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </div>
  )
}

export default App

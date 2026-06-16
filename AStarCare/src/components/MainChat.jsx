import { useState, useRef, useEffect, useMemo } from 'react'
import { Plus, Mic, Send, Image as ImageIcon, Settings, ThumbsUp, ThumbsDown, Copy, Circle, Hourglass, Lightbulb, Camera, Menu, Volume2 } from 'lucide-react'
import { transcribeAudio } from '../services/llmService'
import CameraModal from './CameraModal'

const MAX_IMAGES_PER_MESSAGE = 4
const formatBytes = (bytes = 0) => {
  if (!bytes) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function MainChat({
  onOpenSettings,
  activeSession,
  onSendMessage,
  user,
  onLogout,
  onFeedback,
  onOpenGrafana,
  onExportDpoFeedback,
  onToggleSidebar,
  ttsEnabled = false,
}) {
  const [showPlusMenu, setShowPlusMenu] = useState(false)
  const [showProfileMenu, setShowProfileMenu] = useState(false)
  const [showCamera, setShowCamera] = useState(false)
  const [inputValue, setInputValue] = useState('')
  const [isListening, setIsListening] = useState(false)
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [toastMsg, setToastMsg] = useState('')
  const mediaRecorderRef = useRef(null)
  const audioChunksRef = useRef([])
  const toastTimerRef = useRef(null)
  const [selectedImages, setSelectedImages] = useState([])
  const [feedbackState, setFeedbackState] = useState({}) // { [msgId]: 'liked' | 'disliked' | null } – optimistic UI

  const menuRef = useRef(null)
  const profileMenuRef = useRef(null)
  const fileInputRef = useRef(null)
  const textareaRef = useRef(null)
  const chatEndRef = useRef(null)

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [activeSession?.messages])

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) return

    textarea.style.height = '0px'
    textarea.style.height = `${Math.min(textarea.scrollHeight, 220)}px`
  }, [inputValue])

  const imagePreviews = useMemo(() => (
    selectedImages.map((file) => ({
      name: file.name || 'image',
      size: file.size || 0,
      url: URL.createObjectURL(file),
    }))
  ), [selectedImages])

  useEffect(() => {
    return () => {
      imagePreviews.forEach((preview) => URL.revokeObjectURL(preview.url))
    }
  }, [imagePreviews])

  const handleFeedback = async (msg, type) => {
    if (!msg.id) return

    const current = feedbackState[msg.id] !== undefined
      ? feedbackState[msg.id]
      : msg.feedback === 'like' ? 'liked' : msg.feedback === 'dislike' ? 'disliked' : msg.isHelpful ? 'liked' : msg.isUseless ? 'disliked' : null
    const next = current === type ? null : type

    setFeedbackState(prev => ({ ...prev, [msg.id]: next }))
    onFeedback?.(msg.id, next)
  }

  const showToast = (msg) => {
    setToastMsg(msg)
    clearTimeout(toastTimerRef.current)
    toastTimerRef.current = setTimeout(() => setToastMsg(''), 3000)
  }

  // MediaRecorder-based mic (works on Brave — does NOT use Web Speech API)
  const toggleListening = async () => {
    if (isTranscribing) return

    if (isListening) {
      mediaRecorderRef.current?.stop()
      setIsListening(false)
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      audioChunksRef.current = []

      // Pick a format; prefer ogg (natively supported by Gemini inline_data)
      const mimeType = ['audio/ogg;codecs=opus', 'audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
        .find(t => MediaRecorder.isTypeSupported(t)) || ''

      // Strip codec suffix: Gemini requires bare mime type (e.g. 'audio/webm', NOT 'audio/webm;codecs=opus')
      const geminiMimeType = mimeType.split(';')[0] || 'audio/webm'

      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : {})
      mediaRecorderRef.current = recorder

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data)
      }

      recorder.onstop = async () => {
        stream.getTracks().forEach(t => t.stop())
        const blob = new Blob(audioChunksRef.current, { type: geminiMimeType })
        setIsTranscribing(true)
        try {
          const text = await transcribeAudio(blob)
          if (text) {
            setInputValue(prev => (prev ? prev + ' ' : '') + text)
            showToast('Đã điền transcript vào ô chat. Bạn có thể sửa lại rồi bấm Gửi.')
          }
        } catch (err) {
          console.error('Transcription failed:', err)
          showToast('❌ Không thể chuyển âm thanh thành văn bản. Vui lòng thử lại.')
        } finally {
          setIsTranscribing(false)
        }
      }

      recorder.start()
      setIsListening(true)
    } catch (err) {
      console.error('Mic access error:', err)
      alert('Không thể truy cập microphone. Vui lòng kiểm tra quyền trình duyệt.')
    }
  }

  // Close menus on outside click
  useEffect(() => {
    function handleClickOutside(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setShowPlusMenu(false)
      }
      if (profileMenuRef.current && !profileMenuRef.current.contains(event.target)) {
        setShowProfileMenu(false)
      }
    }
    document.addEventListener("mousedown", handleClickOutside)
    return () => document.removeEventListener("mousedown", handleClickOutside)
  }, [])

  const appendImages = (incomingFiles, source = 'ảnh') => {
    const files = Array.from(incomingFiles || []).filter(Boolean)
    if (files.length === 0) return false

    const remainingSlots = MAX_IMAGES_PER_MESSAGE - selectedImages.length
    if (remainingSlots <= 0) {
      showToast(`Chỉ được tải lên tối đa ${MAX_IMAGES_PER_MESSAGE} ảnh cho mỗi tin nhắn.`)
      return false
    }

    const acceptedFiles = files.slice(0, remainingSlots)
    setSelectedImages(prev => [...prev, ...acceptedFiles])

    if (acceptedFiles.length < files.length) {
      showToast(`Chỉ giữ ${MAX_IMAGES_PER_MESSAGE} ảnh đầu tiên cho mỗi tin nhắn.`)
    } else if (source === 'clipboard') {
      showToast('Đã dán ảnh từ clipboard.')
    }

    requestAnimationFrame(() => textareaRef.current?.focus())

    return true
  }

  const handlePasteImages = (event) => {
    const items = Array.from(event.clipboardData?.items || [])
    const imageFiles = items
      .filter(item => item.type?.startsWith('image/'))
      .map(item => item.getAsFile())
      .filter(Boolean)

    if (imageFiles.length === 0) return

    event.preventDefault()
    appendImages(imageFiles, 'clipboard')
    setShowPlusMenu(false)
  }

  const handleSend = async () => {
    if (isSending) return
    if (!inputValue.trim() && selectedImages.length === 0) return

    const text = inputValue
    const imgs = selectedImages
    setInputValue('')
    setSelectedImages([])
    setShowPlusMenu(false)
    setIsSending(true)
    try {
      await onSendMessage(text, imgs)
    } finally {
      setIsSending(false)
      requestAnimationFrame(() => textareaRef.current?.focus())
    }
  }

  return (
    <div className="main-content">
      <div className="header" style={{ position: 'relative' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <button className="mobile-menu-btn icon-btn" onClick={onToggleSidebar} title="Mở menu" aria-label="Mở sidebar">
            <Menu size={20} />
          </button>
          <img src="/name.png" alt="A* Care" style={{ height: '48px', objectFit: 'contain' }} />
        </div>
        {activeSession?.title && (
          <div className="session-title-header" style={{
            position: 'absolute', left: '50%', transform: 'translateX(-50%)',
            fontWeight: 600, fontSize: '1rem',
            color: 'var(--text-primary)',
            maxWidth: '40%', overflow: 'hidden',
            whiteSpace: 'nowrap', textOverflow: 'ellipsis',
            pointerEvents: 'none'
          }}>
            {activeSession.title}
          </div>
        )}
        <div className="user-profile" style={{ position: 'relative' }} ref={profileMenuRef}>
          <div className="user-info">
            <span className="user-name">{user?.username || 'Khách'}</span>
            <span className="user-role">{user?.roleLabel || 'Khách'}</span>
          </div>
          <div className="avatar" onClick={() => setShowProfileMenu(!showProfileMenu)} style={{ cursor: 'pointer' }}>
            {(user?.username || 'K').charAt(0).toUpperCase()}
          </div>
          
          {showProfileMenu && (
            <div className="profile-popover">
              <div className="profile-popover-header">
                <div><strong>Xin chào {user?.username || 'Khách'}</strong></div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>{user?.roleLabel || 'Khách'}</div>
              </div>
              <div className="profile-popover-body">
                {user?.isLoggedIn ? 'Phiên đăng nhập được đồng bộ từ hệ thống A* Care.' : 'Đăng nhập ở hệ thống A* Care để đồng bộ tên tài khoản và vai trò.'}
                {user?.role === 'ADMIN' && (
                  <div className="profile-action-list">
                    <button type="button" className="profile-action-btn" onClick={() => { setShowProfileMenu(false); onOpenGrafana?.() }}>
                      Quản lý tài nguyên
                    </button>
                    <button type="button" className="profile-action-btn" onClick={() => { setShowProfileMenu(false); onExportDpoFeedback?.() }}>
                      Xuất phản hồi DPO
                    </button>
                  </div>
                )}
                {user?.isLoggedIn && (
                  <button type="button" className="profile-logout-btn" onClick={() => { setShowProfileMenu(false); onLogout?.() }}>
                    Đăng xuất
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Toast notification */}
      {toastMsg && (
        <div style={{
          position: 'fixed', bottom: 100, left: '50%', transform: 'translateX(-50%)',
          background: 'rgba(30,30,30,0.92)', color: '#fff',
          padding: '10px 20px', borderRadius: 24,
          fontSize: '0.85rem', zIndex: 9999,
          boxShadow: '0 4px 16px rgba(0,0,0,0.3)',
          animation: 'fadeIn 0.2s ease-out'
        }}>
          {toastMsg}
        </div>
      )}

      <div className="chat-area">
        <div className="chat-container">
          {(!activeSession || activeSession.messages?.length === 0) ? (
            <div className="welcome-screen">
              <img src="/logo.png" alt="A* Care" className="welcome-logo" />
              <h1 className="welcome-heading">Clinic AI sẵn sàng hỗ trợ bạn.</h1>
              <p className="welcome-sub">Hỏi về tài liệu, xét nghiệm, thuốc, triệu chứng hoặc đính kèm ảnh<br/>dể phân tích nhanh trong cùng một khung chat.</p>
              <div className="suggestions-grid">
                {[
                  'Tóm tắt giúp tôi các điểm quan trọng của kết quả xét nghiệm máu gần đây.',
                  'Nếu đau họng kèm sốt nhẹ trong 2 ngày thì nên theo dõi những dấu hiệu nào?',
                  'So sánh giúp tôi công dụng và lưu ý của hai loại thuốc tôi đang dùng.',
                  'Hãy gợi ý các câu hỏi nên hỏi bác sĩ trong buổi tái khám sắp tới.',
                ].map((prompt, i) => (
                  <button key={i} className="suggestion-card" onClick={() => onSendMessage(prompt)}>
                    <Lightbulb size={18} className="suggestion-icon" />
                    <span>{prompt}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            activeSession.messages.map((msg, idx) => (
              <div key={idx} className={`message ${msg.sender}`}>
                {msg.sender === 'bot' && (
                  <div className="bot-avatar">
                    <img src="/logo.png" alt="A* Care" style={{ width: '100%', height: '100%', objectFit: 'contain', borderRadius: '50%' }} />
                  </div>
                )}
                <div>
                  <div className="message-bubble" style={{ color: msg.is_error ? 'red' : 'inherit' }}>
                    {msg.image_urls && msg.image_urls.length > 0 && (
                      <div style={{ display: 'flex', gap: '8px', marginBottom: '8px', flexWrap: 'wrap' }}>
                        {msg.image_urls.map((url, i) => (
                          <img key={i} src={url} alt="Uploaded" style={{ maxWidth: '200px', borderRadius: '8px' }} />
                        ))}
                      </div>
                    )}
                    {msg._loading ? (
                      <span className="loading-dots"><span>.</span><span>.</span><span>.</span></span>
                    ) : msg.text}
                  </div>
                  {msg.sender === 'bot' && !msg._loading && (
                    <div className="message-actions">
                      {(() => {
                        const persistedFeedback = msg.feedback === 'like' ? 'liked' : msg.feedback === 'dislike' ? 'disliked' : null
                        const isLiked = feedbackState[msg.id] !== undefined ? feedbackState[msg.id] === 'liked' : persistedFeedback === 'liked' || msg.isHelpful
                        const isDisliked = feedbackState[msg.id] !== undefined ? feedbackState[msg.id] === 'disliked' : persistedFeedback === 'disliked' || msg.isUseless
                        return (
                          <>
                            <button 
                              className={`action-btn${isLiked ? ' liked' : ''}`}
                              onClick={() => handleFeedback(msg, 'liked')}
                              title="Hữu ích"
                            >
                              <ThumbsUp size={16} fill={isLiked ? 'currentColor' : 'none'} />
                            </button>
                            <button 
                              className={`action-btn${isDisliked ? ' disliked' : ''}`}
                              onClick={() => handleFeedback(msg, 'disliked')}
                              title="Không hữu ích"
                            >
                              <ThumbsDown size={16} fill={isDisliked ? 'currentColor' : 'none'} />
                            </button>
                          </>
                        )
                      })()}
                      <button 
                        className="action-btn"
                        onClick={() => {
                          navigator.clipboard.writeText(msg.text)
                          showToast('Đã copy tin nhắn!')
                        }}
                        title="Copy"
                      >
                        <Copy size={16} />
                      </button>
                    </div>
                  )}
                  {msg.sender === 'bot' && !msg._loading && msg.tts?.audio_base64 && msg.tts?.content_type && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, color: 'var(--text-secondary)' }}>
                      <Volume2 size={16} />
                      <audio
                        controls
                        src={`data:${msg.tts.content_type};base64,${msg.tts.audio_base64}`}
                        style={{ width: 'min(360px, 70vw)', height: 32 }}
                      />
                    </div>
                  )}
                  {ttsEnabled && msg.sender === 'bot' && !msg._loading && msg.tts?.error && (
                    <div style={{ marginTop: 6, fontSize: '0.78rem', color: '#dc2626' }}>
                      Không tạo được audio: {msg.tts.error}
                    </div>
                  )}
                </div>
              </div>
            ))
          )}

          <div ref={chatEndRef} />
        </div>
      </div>

      <div className="input-area">
        <div className="input-container">
          <input 
            type="file" 
            ref={fileInputRef} 
            style={{ display: 'none' }} 
            multiple
            accept="image/*"
            onChange={(e) => {
              appendImages(e.target.files, 'upload')
              e.target.value = ''
              setShowPlusMenu(false)
            }} 
          />
          {showCamera && (
            <CameraModal 
              onClose={() => setShowCamera(false)} 
              onCapture={(file) => {
                appendImages([file], 'camera')
                setShowCamera(false)
              }} 
            />
          )}
          {imagePreviews.length > 0 && (
            <div className="attachment-strip">
              {imagePreviews.map((preview, idx) => (
                <div key={`${preview.name}-${idx}`} className="attachment-chip">
                  <img src={preview.url} alt={preview.name} className="attachment-chip-image" />
                  <div className="attachment-chip-meta">
                    <span className="attachment-chip-name">{preview.name}</span>
                    <span className="attachment-chip-size">{formatBytes(preview.size)}</span>
                  </div>
                  <button
                    type="button"
                    className="attachment-chip-remove"
                    onClick={() => setSelectedImages(prev => prev.filter((_, i) => i !== idx))}
                    aria-label={`Xóa ${preview.name}`}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
          {showPlusMenu && (
            <div className="plus-menu" ref={menuRef}>
              <div className="menu-item" onClick={() => fileInputRef.current.click()}>
                <ImageIcon size={18} />
                <span>Tải ảnh lên...</span>
              </div>
              <div className="menu-item" onClick={() => {
                setShowCamera(true);
                setShowPlusMenu(false);
              }}>
                <Camera size={18} />
                <span>Chụp ảnh...</span>
              </div>
              <div className="menu-item" onClick={() => {
                setShowPlusMenu(false)
                onOpenSettings()
              }}>
                <Settings size={18} />
                <span>Cài đặt</span>
              </div>
            </div>
          )}

          <div className="input-wrapper">
            <button 
              type="button"
              className="icon-btn" 
              onClick={() => setShowPlusMenu(!showPlusMenu)}
            >
              <Plus size={20} />
            </button>
            <textarea
              ref={textareaRef}
              placeholder="Ask A* Care anything..." 
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              onPaste={handlePasteImages}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !isSending && (inputValue.trim() || selectedImages.length > 0)) {
                  e.preventDefault()
                  handleSend()
                }
              }}
              rows={1}
            />
            <button type="button" className={`icon-btn ${isListening ? 'recording' : ''}`} onClick={toggleListening}
              disabled={isTranscribing}
              title={isListening ? 'Dừng ghi âm' : isTranscribing ? 'Đang xử lý...' : 'Ghi âm giọng nói'}
            >
              {isTranscribing
                ? <Hourglass size={20} className="spin-hourglass" />
                : isListening
                ? <Circle size={20} fill="currentColor" className="record-icon" />
                : <Mic size={20} />}
            </button>
            <button 
              type="button"
              className="icon-btn" 
              disabled={isSending || (!inputValue.trim() && selectedImages.length === 0)} 
              onClick={handleSend}
            >
              <Send size={20} />
            </button>
          </div>
          
          <div className="disclaimer">
            A* Care có thể chưa chính xác 100%. Hãy kiểm tra lại với bác sĩ.
          </div>
        </div>
      </div>
    </div>
  )
}

export default MainChat

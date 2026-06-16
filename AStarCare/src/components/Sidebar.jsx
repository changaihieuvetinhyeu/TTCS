import { useMemo, useState } from 'react'
import { Plus, Menu, Moon, Sun, HelpCircle, History, Trash2, Volume2 } from 'lucide-react'

const formatSessionTime = (iso) => {
  try {
    return new Intl.DateTimeFormat('vi-VN', {
      hour: '2-digit',
      minute: '2-digit',
      day: '2-digit',
      month: '2-digit',
    }).format(new Date(iso))
  } catch {
    return ''
  }
}

const getSessionGroupLabel = (iso) => {
  const updatedAt = new Date(iso)
  const today = new Date()
  const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  const startOfUpdated = new Date(updatedAt.getFullYear(), updatedAt.getMonth(), updatedAt.getDate())
  const diffDays = Math.round((startOfToday.getTime() - startOfUpdated.getTime()) / 86400000)

  if (diffDays <= 0) return 'Hôm nay'
  if (diffDays === 1) return 'Hôm qua'
  if (diffDays < 7) return '7 ngày gần đây'
  return 'Cũ hơn'
}

function Sidebar({ isDarkMode, setIsDarkMode, onOpenHelp, isOpen, onToggleSidebar, sessions, activeSessionId, onSelectSession, onNewConsultation, onDeleteSession, activeView, onSetActiveView }) {
  const [hoveredId, setHoveredId] = useState(null)
  const groupedSessions = useMemo(() => {
    const groups = new Map()
    sessions.forEach((session) => {
      const label = getSessionGroupLabel(session.updated_at || session.created_at)
      const items = groups.get(label) || []
      items.push(session)
      groups.set(label, items)
    })
    return Array.from(groups.entries())
  }, [sessions])

  return (
    <div className={`sidebar ${isOpen ? 'open' : 'closed'}`}>
      <div className="sidebar-header">
        <button className="icon-btn" onClick={onToggleSidebar} title="Đóng/mở sidebar">
          <Menu className="menu-icon" />
        </button>
      </div>

      {!isOpen && (
        <div style={{ display: 'flex', justifyContent: 'center', marginTop: '16px' }}>
          <button 
            className="icon-btn" 
            style={{ backgroundColor: 'var(--primary-color)', color: 'white' }} 
            onClick={onNewConsultation} 
            title="Cuộc trò chuyện mới"
          >
            <Plus size={20} />
          </button>
        </div>
      )}

      {isOpen && (
        <>
          <button className="new-chat-btn" onClick={onNewConsultation}>
            <Plus size={20} />
            New Consultation
          </button>

          <div className="history-section">
            {groupedSessions.map(([label, items]) => (
              <div key={label}>
                <div className="history-title">{label}</div>
                {items.map(session => (
                  <div 
                    key={session.id} 
                    className={`history-item ${activeSessionId === session.id ? 'active' : ''}`}
                    onClick={() => onSelectSession(session.id)}
                    onMouseEnter={() => setHoveredId(session.id)}
                    onMouseLeave={() => setHoveredId(null)}
                    style={{ 
                      cursor: 'pointer',
                      position: 'relative',
                      backgroundColor: activeSessionId === session.id ? 'var(--bg-hover)' : 'var(--bg-main)' 
                    }}
                  >
                    <History size={16} className="shrink-0" />
                    <div style={{ minWidth: 0, flex: 1, display: 'flex', flexDirection: 'column', gap: '2px' }}>
                      <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {session.title}
                      </span>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-secondary)' }}>
                        {formatSessionTime(session.updated_at || session.created_at)}
                      </span>
                    </div>
                    {hoveredId === session.id && (
                      <button
                        title="Xóa cuộc trò chuyện"
                        onClick={(e) => { e.stopPropagation(); onDeleteSession(session.id) }}
                        style={{
                          background: 'none', border: 'none', cursor: 'pointer',
                          color: 'var(--text-secondary)', padding: '2px 4px',
                          display: 'flex', alignItems: 'center', borderRadius: 4,
                          flexShrink: 0,
                        }}
                        onMouseEnter={e => e.currentTarget.style.color = '#ef4444'}
                        onMouseLeave={e => e.currentTarget.style.color = 'var(--text-secondary)'}
                      >
                        <Trash2 size={14} />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            ))}
          </div>

          <div className="sidebar-footer">
            <div
              className={`footer-item${activeView === 'tts-test' ? ' active' : ''}`}
              onClick={() => onSetActiveView(activeView === 'tts-test' ? 'chat' : 'tts-test')}
            >
              <div className="footer-item-left">
                <Volume2 size={20} />
                <span>T2S Test</span>
              </div>
            </div>

            <div className="footer-item" onClick={() => setIsDarkMode(!isDarkMode)}>
              <div className="footer-item-left">
                {isDarkMode ? <Moon size={20} /> : <Sun size={20} />}
                <span>{isDarkMode ? 'Dark Mode' : 'Light Mode'}</span>
              </div>
              <label className="switch" onClick={(e) => e.stopPropagation()}>
                <input 
                  type="checkbox" 
                  checked={isDarkMode} 
                  onChange={() => setIsDarkMode(!isDarkMode)} 
                />
                <span className="slider"></span>
              </label>
            </div>
            
            <div className="footer-item" onClick={onOpenHelp}>
              <div className="footer-item-left">
                <HelpCircle size={20} />
                <span>Help Center</span>
              </div>
            </div>
          </div>
        </>
      )}

      {!isOpen && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', padding: '8px 0', gap: '4px' }}>
          <button
            className={`icon-btn${activeView === 'tts-test' ? ' icon-btn-active' : ''}`}
            onClick={() => onSetActiveView(activeView === 'tts-test' ? 'chat' : 'tts-test')}
            title="T2S Test"
          >
            <Volume2 size={18} />
          </button>
          {sessions && sessions.map(session => (
            <button
              key={session.id}
              className={`icon-btn ${activeSessionId === session.id ? 'icon-btn-active' : ''}`}
              onClick={() => onSelectSession(session.id)}
              title={session.title}
            >
              <History size={18} />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export default Sidebar

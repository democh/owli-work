import { Globe, X as XIcon } from 'lucide-react'

interface BrowserToolbarProps {
  url: string
  title: string
  sessionActive: boolean
  connected: boolean
  onNavigate?: (url: string) => void
  onClose: () => void
}

export function BrowserToolbar({
  url,
  title,
  sessionActive,
  connected,
  onClose,
}: BrowserToolbarProps) {
  return (
    <div className="browser-toolbar">
      <div className="browser-toolbar-status">
        <span className={`status-dot ${connected ? 'connected' : 'disconnected'}`} />
      </div>

      <div className="browser-toolbar-url" title={title || url}>
        <Globe size={14} className="url-icon" />
        <span className="url-input">{url || '输入 URL 导航...'}</span>
      </div>

      {sessionActive && (
        <button
          className="browser-toolbar-btn"
          onClick={onClose}
          title="关闭浏览器"
        >
          <XIcon size={14} />
        </button>
      )}
    </div>
  )
}

import { Server, X as XIcon } from 'lucide-react'

interface SSHToolbarProps {
  host: string
  username: string
  sessionActive: boolean
  connected: boolean
  onDisconnect: () => void
}

export function SSHToolbar({
  host,
  username,
  sessionActive,
  connected,
  onDisconnect,
}: SSHToolbarProps) {
  return (
    <div className="ssh-toolbar">
      <div className="ssh-toolbar-status">
        <span className={`status-dot ${connected && sessionActive ? 'connected' : 'disconnected'}`} />
      </div>

      <div className="ssh-toolbar-info" title={`${username}@${host}`}>
        <Server size={14} className="ssh-toolbar-icon" />
        <span className="ssh-toolbar-label">
          {sessionActive ? `${username}@${host}` : 'SSH 终端'}
        </span>
      </div>

      {sessionActive && (
        <button
          className="ssh-toolbar-btn"
          onClick={onDisconnect}
          title="断开连接"
        >
          <XIcon size={14} />
        </button>
      )}
    </div>
  )
}

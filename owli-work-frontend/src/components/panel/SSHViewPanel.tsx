/**
 * SSH 终端视图面板（多 Tab）
 */
import { useEffect, useState } from 'react'
import { useSSHStore } from '@/stores/sshStore'
import { SSHConnectForm } from '../ssh/SSHConnectForm'
import { SSHConnectionHistory } from '../ssh/SSHConnectionHistory'
import { TerminalView } from '../ssh/TerminalView'
import { ScrollableTabs } from '../ui/ScrollableTabs'
import { Plus, X as XIcon, Terminal } from 'lucide-react'

export function SSHViewPanel() {
  const sessions = useSSHStore((s) => s.sessions)
  const activeSessionId = useSSHStore((s) => s.activeSessionId)
  const connected = useSSHStore((s) => s.connected)
  const error = useSSHStore((s) => s.error)
  const hasSessions = sessions.length > 0
  const [showConnectForm, setShowConnectForm] = useState(false)

  useEffect(() => {
    if (activeSessionId && sessions.find(s => s.sessionId === activeSessionId)) {
      setShowConnectForm(false)
    }
  }, [activeSessionId, sessions])

  useEffect(() => {
    if (!hasSessions) setShowConnectForm(true)
  }, [hasSessions])

  return (
    <div className="ssh-view-panel">
      <div className="ssh-tabs-bar">
        <ScrollableTabs className="ssh-tabs-scroll">
          {sessions.map((s) => (
            <div
              key={s.sessionId}
              className={`ssh-tab ${s.sessionId === activeSessionId && !showConnectForm ? 'active' : ''}`}
              onClick={() => { setShowConnectForm(false); useSSHStore.getState().switchSession(s.sessionId) }}
            >
              <Terminal size={12} />
              <span className="ssh-tab-label">{s.username}@{s.host}</span>
              <button className="ssh-tab-close" onClick={(e) => { e.stopPropagation(); useSSHStore.getState().disconnectSSH(s.sessionId) }} title="断开连接">
                <XIcon size={10} />
              </button>
            </div>
          ))}
        </ScrollableTabs>
        <button className="ssh-tab-new" onClick={() => setShowConnectForm(true)} title="新建连接">
          <Plus size={14} />
        </button>
      </div>
      {sessions.map((s) => {
        const visible = s.sessionId === activeSessionId && !showConnectForm
        return (
          <div key={s.sessionId} className="ssh-terminal-wrapper" style={{ display: visible ? 'flex' : 'none' }}>
            <TerminalView
              sessionId={s.sessionId} visible={visible}
              onInput={(data) => useSSHStore.getState().sendInput(data, s.sessionId)}
              onResize={(cols, rows) => useSSHStore.getState().resize(cols, rows, s.sessionId)}
              registerOutput={useSSHStore.getState().registerOutput}
            />
          </div>
        )
      })}
      {(showConnectForm || !hasSessions) && (
        <div className="ssh-connect-view">
          <div className="ssh-connect-sidebar">
            <SSHConnectionHistory />
          </div>
          <div className="ssh-connect-main">
            <SSHConnectForm
              connected={connected} error={error}
              onConnect={(config) => { useSSHStore.getState().connectSSH(config); setShowConnectForm(false) }}
              onClearError={() => useSSHStore.getState().clearError()}
            />
          </div>
        </div>
      )}
      {error && hasSessions && <div className="ssh-panel-error">{error}</div>}
    </div>
  )
}

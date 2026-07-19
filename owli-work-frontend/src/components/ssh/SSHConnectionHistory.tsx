/**
 * SSH 连接历史组件
 *
 * 功能：
 * - 列表展示所有保存的 SSH 连接配置
 * - 一键重连（密码认证弹密码框，密钥认证直接连接）
 * - 删除已保存的连接
 * - 空状态提示
 */
import { useState, useEffect, useCallback } from 'react'
import { Trash2, Link2, History, Server, KeyRound, Loader2 } from 'lucide-react'
import { useSSHStore } from '@/stores/sshStore'
import type { SavedSSHConnection } from '@/stores/sshStore'

function formatDate(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' }) +
      ' ' + d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  } catch {
    return ''
  }
}

export function SSHConnectionHistory() {
  const savedConnections = useSSHStore((s) => s.savedConnections)
  const loadSavedConnections = useSSHStore((s) => s.loadSavedConnections)
  const deleteSavedConnection = useSSHStore((s) => s.deleteSavedConnection)
  const reconnect = useSSHStore((s) => s.reconnect)
  const [passwordInput, setPasswordInput] = useState<SavedSSHConnection | null>(null)
  const [password, setPassword] = useState('')
  const [connecting, setConnecting] = useState(false)

  useEffect(() => {
    loadSavedConnections()
  }, [loadSavedConnections])

  const handleReconnect = useCallback((conn: SavedSSHConnection) => {
    if (conn.auth_mode === 'key') {
      // 密钥认证：直接重连
      reconnect(conn)
    } else if (conn.password) {
      // 已保存密码，一键直连
      reconnect(conn)
    } else {
      // 密码认证但未保存密码：弹密码框
      setPasswordInput(conn)
      setPassword('')
    }
  }, [reconnect])

  const handlePasswordSubmit = useCallback(() => {
    if (!passwordInput) return
    setConnecting(true)
    reconnect(passwordInput, password)
    setPasswordInput(null)
    setPassword('')
    setConnecting(false)
  }, [passwordInput, password, reconnect])

  const handleDelete = useCallback(async (id: string) => {
    await deleteSavedConnection(id)
  }, [deleteSavedConnection])

  return (
    <div className="ssh-connection-history">
      <div className="connection-history-header">
        <span className="connection-history-title">
          <History size={14} />
          <span>SSH 连接历史</span>
          {savedConnections.length > 0 && (
            <span className="connection-history-count">{savedConnections.length}</span>
          )}
        </span>
      </div>

      <div className="connection-history-list">
        {savedConnections.length === 0 ? (
          <div className="connection-history-empty">暂无保存的 SSH 连接</div>
        ) : (
          savedConnections.map((conn) => (
            <div
              key={conn.id}
              className="connection-history-item"
              title={`${conn.username}@${conn.host}:${conn.port} (${conn.auth_mode === 'key' ? '密钥' : '密码'})  ${formatDate(conn.saved_at)}`}
            >
              <div className="connection-history-item-icon">
                <Server size={14} />
              </div>
              <div className="connection-history-item-info">
                <div className="connection-history-item-name">{conn.name}</div>
                <div className="connection-history-item-meta">
                  <span>{conn.host}:{conn.port}</span>
                  {conn.auth_mode === 'key' && (
                    <span className="ssh-auth-badge key">
                      <KeyRound size={10} />
                      密钥
                    </span>
                  )}
                  {conn.auth_mode === 'password' && (
                    <span className="ssh-auth-badge password">密码</span>
                  )}
                  <span>{formatDate(conn.saved_at)}</span>
                </div>
              </div>
              <div className="connection-history-item-actions">
                <button
                  className="connection-history-item-btn connect"
                  onClick={() => handleReconnect(conn)}
                  disabled={connecting}
                  title="连接"
                >
                  {connecting ? <Loader2 size={12} className="spin" /> : <Link2 size={12} />}
                </button>
                <button
                  className="connection-history-item-btn delete"
                  onClick={() => handleDelete(conn.id)}
                  title="删除"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            </div>
          ))
        )}
      </div>

      {/* 密码输入弹窗 */}
      {passwordInput && (
        <div className="connection-password-modal" onClick={() => setPasswordInput(null)}>
          <div className="connection-password-dialog" onClick={(e) => e.stopPropagation()}>
            <div className="connection-password-title">
              连接 {passwordInput.name}
            </div>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="输入密码"
              className="connection-password-input"
              autoFocus
              onKeyDown={(e) => {
                if (e.key === 'Enter') handlePasswordSubmit()
                if (e.key === 'Escape') setPasswordInput(null)
              }}
            />
            <div className="connection-password-actions">
              <button
                className="connection-password-btn cancel"
                onClick={() => setPasswordInput(null)}
              >
                取消
              </button>
              <button
                className="connection-password-btn confirm"
                onClick={handlePasswordSubmit}
                disabled={connecting}
              >
                {connecting ? '连接中...' : '连接'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

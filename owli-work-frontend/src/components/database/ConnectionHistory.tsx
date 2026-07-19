/**
 * 连接历史组件
 *
 * 功能：
 * - 列表展示所有保存的连接配置
 * - 一键重连（MySQL/PG 弹密码框，SQLite 直接连接）
 * - 删除已保存的连接
 * - 空状态提示
 */
import { useState, useEffect, useCallback } from 'react'
import { Database, Trash2, Link2, History, Loader2 } from 'lucide-react'
import { useDatabaseStore } from '@/stores/databaseStore'
import type { SavedConnection } from '@/stores/databaseStore'

function formatDate(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' }) +
      ' ' + d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  } catch {
    return ''
  }
}

function getDbIcon(_dbType: string) {
  return <Database size={14} />
}

export function ConnectionHistory() {
  const savedConnections = useDatabaseStore((s) => s.savedConnections)
  const loading = useDatabaseStore((s) => s.loading)
  const loadSavedConnections = useDatabaseStore((s) => s.loadSavedConnections)
  const deleteSavedConnection = useDatabaseStore((s) => s.deleteSavedConnection)
  const reconnect = useDatabaseStore((s) => s.reconnect)
  const [passwordInput, setPasswordInput] = useState<SavedConnection | null>(null)
  const [password, setPassword] = useState('')

  useEffect(() => {
    loadSavedConnections()
  }, [loadSavedConnections])

  const handleReconnect = useCallback(async (conn: SavedConnection) => {
    if (conn.db_type === 'sqlite') {
      // SQLite 不需要密码，直接连接
      await reconnect(conn)
    } else if (conn.password) {
      // 已保存密码，一键直连
      await reconnect(conn)
    } else {
      // MySQL/PostgreSQL 需要密码
      setPasswordInput(conn)
      setPassword('')
    }
  }, [reconnect])

  const handlePasswordSubmit = useCallback(async () => {
    if (!passwordInput) return
    await reconnect(passwordInput, password)
    setPasswordInput(null)
    setPassword('')
  }, [passwordInput, password, reconnect])

  const handleDelete = useCallback(async (id: string) => {
    await deleteSavedConnection(id)
  }, [deleteSavedConnection])

  return (
    <div className="connection-history">
      <div className="connection-history-header">
        <span className="connection-history-title">
          <History size={14} />
          <span>已保存的连接</span>
          {savedConnections.length > 0 && (
            <span className="connection-history-count">{savedConnections.length}</span>
          )}
        </span>
      </div>

      <div className="connection-history-list">
        {savedConnections.length === 0 ? (
          <div className="connection-history-empty">暂无保存的连接</div>
        ) : (
          savedConnections.map((conn) => (
            <div
              key={conn.id}
              className="connection-history-item"
              title={`${conn.db_type}://${conn.host}:${conn.port}/${conn.database}  ${formatDate(conn.saved_at)}`}
            >
              <div className="connection-history-item-icon">
                {getDbIcon(conn.db_type)}
              </div>
              <div className="connection-history-item-info">
                <div className="connection-history-item-name">{conn.name}</div>
                <div className="connection-history-item-meta">
                  <span>{conn.db_type}</span>
                  {conn.db_type !== 'sqlite' && (
                    <span>{conn.host}:{conn.port}/{conn.database}</span>
                  )}
                  <span>{formatDate(conn.saved_at)}</span>
                </div>
              </div>
              <div className="connection-history-item-actions">
                <button
                  className="connection-history-item-btn connect"
                  onClick={() => handleReconnect(conn)}
                  disabled={loading}
                  title="连接"
                >
                  {loading ? <Loader2 size={12} className="spin" /> : <Link2 size={12} />}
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

      {/* MySQL/PG 密码输入弹窗 */}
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
                disabled={loading}
              >
                {loading ? '连接中...' : '连接'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

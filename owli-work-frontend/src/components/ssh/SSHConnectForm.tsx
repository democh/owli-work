import { useState } from 'react'
import { LogIn, KeyRound } from 'lucide-react'
import { useSSHStore } from '@/stores/sshStore'
import type { SSHConfig } from '@/stores/sshStore'

interface SSHConnectFormProps {
  connected: boolean
  error: string | null
  onConnect: (config: SSHConfig) => void
  onClearError: () => void
}

export function SSHConnectForm({ connected, error, onConnect, onClearError }: SSHConnectFormProps) {
  // 从后端 store 获取最近一次连接配置用于预填充
  const savedConnections = useSSHStore((s) => s.savedConnections)
  const latest = savedConnections.length > 0 ? savedConnections[0] : null

  const [host, setHost] = useState(() => latest?.host || '')
  const [port, setPort] = useState(() => latest?.port || 22)
  const [username, setUsername] = useState(() => latest?.username || 'root')
  const [password, setPassword] = useState('')
  const [keyPath, setKeyPath] = useState(() => latest?.key_path || '')
  const [authMode, setAuthMode] = useState<'password' | 'key'>(() => latest?.auth_mode === 'key' ? 'key' : 'password')

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!host.trim()) return

    const config: SSHConfig = {
      host: host.trim(),
      port: Number(port) || 22,
      username: username.trim() || 'root',
      password: authMode === 'password' ? password : undefined,
      key_path: authMode === 'key' ? keyPath.trim() : undefined,
    }

    // 后端在连接成功后自动保存，无需前端手动保存
    onClearError()
    onConnect(config)
  }

  if (!connected) {
    return (
      <div className="ssh-connect-form">
        <div className="ssh-connect-placeholder">
          <p>WebSocket 连接中...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="ssh-connect-form">
      <form onSubmit={handleSubmit}>
        <div className="ssh-form-header">
          <KeyRound size={20} />
          <span>SSH 连接</span>
        </div>

        {error && (
          <div className="ssh-form-error">
            {error}
            <button type="button" className="ssh-form-error-close" onClick={onClearError}>&times;</button>
          </div>
        )}

        <div className="ssh-form-row">
          <label>主机</label>
          <input
            type="text"
            value={host}
            onChange={e => setHost(e.target.value)}
            placeholder="192.168.1.100"
            autoFocus
            required
          />
        </div>

        <div className="ssh-form-row ssh-form-row-compact">
          <div className="ssh-form-field">
            <label>端口</label>
            <input
              type="number"
              value={port}
              onChange={e => setPort(Number(e.target.value))}
              min={1}
              max={65535}
            />
          </div>
          <div className="ssh-form-field ssh-form-field-wide">
            <label>用户名</label>
            <input
              type="text"
              value={username}
              onChange={e => setUsername(e.target.value)}
              placeholder="root"
            />
          </div>
        </div>

        <div className="ssh-form-row">
          <div className="ssh-form-auth-tabs">
            <button
              type="button"
              className={`ssh-auth-tab ${authMode === 'password' ? 'active' : ''}`}
              onClick={() => setAuthMode('password')}
            >
              密码
            </button>
            <button
              type="button"
              className={`ssh-auth-tab ${authMode === 'key' ? 'active' : ''}`}
              onClick={() => setAuthMode('key')}
            >
              密钥
            </button>
          </div>
        </div>

        {authMode === 'password' ? (
          <div className="ssh-form-row">
            <label>密码</label>
            <input
              type="password"
              value={password}
              onChange={e => setPassword(e.target.value)}
              placeholder="输入密码"
            />
          </div>
        ) : (
          <div className="ssh-form-row">
            <label>密钥路径</label>
            <input
              type="text"
              value={keyPath}
              onChange={e => setKeyPath(e.target.value)}
              placeholder="~/.ssh/id_rsa"
            />
          </div>
        )}

        <button type="submit" className="ssh-connect-btn" disabled={!host.trim()}>
          <LogIn size={14} />
          <span>连接</span>
        </button>
      </form>
    </div>
  )
}

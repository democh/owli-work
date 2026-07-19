/**
 * 数据库连接表单
 *
 * 支持 MySQL / PostgreSQL / SQLite 三种数据库类型。
 * MySQL/PostgreSQL：host + port + username + password + database
 * SQLite：文件路径
 *
 * 持久化策略（修复刷新后密码丢失导致 using password: NO）：
 * - 非敏感字段（dbType/host/port/username/database）→ localStorage（长期保留）
 * - 密码 → sessionStorage（会话级：刷新不丢，关闭标签页即清除）
 *   不用 localStorage 明文存密码，控制泄露面；不用加密存储避免引入额外依赖。
 */
import { useState } from 'react'
import { Database, LogIn } from 'lucide-react'
import type { DBType } from '@/stores/databaseStore'

interface DBConnectConfig {
  dbType: DBType
  host: string
  port: number
  username: string
  password: string
  database: string
}

interface DBConnectFormProps {
  loading: boolean
  error: string | null
  onConnect: (config: DBConnectConfig) => void
  onClearError: () => void
  onCancel?: () => void
}

const STORAGE_KEY = 'owli-db-last'
// 密码单独走 sessionStorage：会话级保留，刷新不丢，关闭标签页自动清除
const PASSWORD_STORAGE_KEY = 'owli-db-pwd'

function loadLastConfig(): Partial<DBConnectConfig> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const pwd = sessionStorage.getItem(PASSWORD_STORAGE_KEY)
    if (raw) {
      const cfg = JSON.parse(raw)
      if (pwd) cfg.password = pwd
      return cfg
    }
    // 即使 localStorage 没有配置，密码也可能存在（切换 dbType 场景）
    if (pwd) return { password: pwd }
  } catch { /* ignore */ }
  return {}
}

function saveLastConfig(config: DBConnectConfig) {
  try {
    // 非敏感字段 → localStorage（长期保留）
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      dbType: config.dbType,
      host: config.host,
      port: config.port,
      username: config.username,
      database: config.database,
    }))
    // 密码 → sessionStorage（会话级，关闭标签页自动清除，避免明文长期留存磁盘）
    sessionStorage.setItem(PASSWORD_STORAGE_KEY, config.password)
  } catch { /* ignore */ }
}

const DB_DEFAULTS: Record<DBType, { port: number; label: string }> = {
  mysql: { port: 3306, label: 'MySQL' },
  postgresql: { port: 5432, label: 'PostgreSQL' },
  sqlite: { port: 0, label: 'SQLite' },
}

export function DBConnectForm({ loading, error, onConnect, onClearError, onCancel }: DBConnectFormProps) {
  const [last] = useState(() => loadLastConfig())
  const [dbType, setDbType] = useState<DBType>(last.dbType || 'mysql')
  const [host, setHost] = useState(last.host || 'localhost')
  const [port, setPort] = useState(last.port || 3306)
  const [username, setUsername] = useState(last.username || 'root')
  // 密码从 sessionStorage 回填，解决刷新后密码框为空导致 using password: NO
  const [password, setPassword] = useState(last.password || '')
  const [database, setDatabase] = useState(last.database || '')

  const handleDbTypeChange = (type: DBType) => {
    setDbType(type)
    setPort(DB_DEFAULTS[type].port)
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (dbType !== 'sqlite' && !host.trim()) return
    if (!database.trim()) return

    const config: DBConnectConfig = {
      dbType,
      host: host.trim(),
      port: dbType === 'sqlite' ? 0 : (Number(port) || DB_DEFAULTS[dbType].port),
      username: username.trim(),
      password,
      database: database.trim(),
    }

    saveLastConfig(config)
    onClearError()
    onConnect(config)
  }

  const isSQLite = dbType === 'sqlite'

  return (
    <div className="db-connect-form">
      <div className="db-connect-header">
        <Database size={24} />
        <h3>连接数据库</h3>
      </div>

      <form onSubmit={handleSubmit}>
        {/* 数据库类型选择 */}
        <div className="db-form-row">
          <label>数据库类型</label>
          <div className="db-type-selector">
            {(Object.keys(DB_DEFAULTS) as DBType[]).map(type => (
              <button
                key={type}
                type="button"
                className={`db-type-btn ${dbType === type ? 'active' : ''}`}
                onClick={() => handleDbTypeChange(type)}
              >
                {DB_DEFAULTS[type].label}
              </button>
            ))}
          </div>
        </div>

        {!isSQLite && (
          <>
            <div className="db-form-row">
              <label>主机地址</label>
              <input
                type="text"
                value={host}
                onChange={e => setHost(e.target.value)}
                placeholder="localhost"
                className="db-form-input"
              />
            </div>
            <div className="db-form-row db-form-row-2col">
              <div>
                <label>端口</label>
                <input
                  type="number"
                  value={port}
                  onChange={e => setPort(Number(e.target.value))}
                  className="db-form-input"
                />
              </div>
              <div>
                <label>用户名</label>
                <input
                  type="text"
                  value={username}
                  onChange={e => setUsername(e.target.value)}
                  className="db-form-input"
                />
              </div>
            </div>
            <div className="db-form-row">
              <label>密码</label>
              <input
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                placeholder="••••••••"
                className="db-form-input"
              />
            </div>
          </>
        )}

        <div className="db-form-row">
          <label>{isSQLite ? '数据库文件路径' : '数据库名'}</label>
          <input
            type="text"
            value={database}
            onChange={e => setDatabase(e.target.value)}
            placeholder={isSQLite ? '/path/to/database.db' : 'my_database'}
            className="db-form-input"
          />
        </div>

        {error && (
          <div className="db-form-error">{error}</div>
        )}

        <button
          type="submit"
          className="db-form-submit"
          disabled={loading}
        >
          <LogIn size={16} />
          <span>{loading ? '连接中...' : '连接'}</span>
        </button>
        {onCancel && (
          <button
            type="button"
            className="db-form-cancel"
            onClick={onCancel}
          >
            取消
          </button>
        )}
      </form>
    </div>
  )
}

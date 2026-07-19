/**
 * 认证配置编辑器
 *
 * 支持 none / bearer / basic / apikey 四种认证类型。
 */
import type { RequestAuth } from '@/stores/apiStore'

interface AuthEditorProps {
  auth: RequestAuth
  onChange: (auth: RequestAuth) => void
}

export function AuthEditor({ auth, onChange }: AuthEditorProps) {
  const authType = auth.type || 'none'

  const handleTypeChange = (type: RequestAuth['type']) => {
    onChange({ type })
  }

  return (
    <div className="api-auth-editor">
      <div className="api-auth-types">
        {(['none', 'bearer', 'basic', 'apikey'] as const).map((t) => (
          <button
            key={t}
            className={`api-auth-type-btn ${authType === t ? 'active' : ''}`}
            onClick={() => handleTypeChange(t)}
          >
            {t === 'none' ? '无认证' : t === 'bearer' ? 'Bearer Token' : t === 'basic' ? 'Basic Auth' : 'API Key'}
          </button>
        ))}
      </div>

      {authType === 'none' && (
        <div className="api-auth-none">此请求不使用认证</div>
      )}

      {authType === 'bearer' && (
        <div className="api-auth-form">
          <label className="api-auth-label">Token</label>
          <input
            className="api-auth-input"
            type="password"
            value={auth.token || ''}
            onChange={(e) => onChange({ ...auth, token: e.target.value })}
            placeholder="Bearer token 值，支持 {{variable}}"
          />
        </div>
      )}

      {authType === 'basic' && (
        <div className="api-auth-form">
          <div className="api-auth-field">
            <label className="api-auth-label">用户名</label>
            <input
              className="api-auth-input"
              value={auth.username || ''}
              onChange={(e) => onChange({ ...auth, username: e.target.value })}
              placeholder="用户名，支持 {{variable}}"
            />
          </div>
          <div className="api-auth-field">
            <label className="api-auth-label">密码</label>
            <input
              className="api-auth-input"
              type="password"
              value={auth.password || ''}
              onChange={(e) => onChange({ ...auth, password: e.target.value })}
              placeholder="密码，支持 {{variable}}"
            />
          </div>
        </div>
      )}

      {authType === 'apikey' && (
        <div className="api-auth-form">
          <div className="api-auth-field">
            <label className="api-auth-label">Key</label>
            <input
              className="api-auth-input"
              value={auth.key || ''}
              onChange={(e) => onChange({ ...auth, key: e.target.value })}
              placeholder="Header/Query 参数名，如 X-API-Key"
            />
          </div>
          <div className="api-auth-field">
            <label className="api-auth-label">Value</label>
            <input
              className="api-auth-input"
              type="password"
              value={auth.value || ''}
              onChange={(e) => onChange({ ...auth, value: e.target.value })}
              placeholder="API Key 值，支持 {{variable}}"
            />
          </div>
          <div className="api-auth-field">
            <label className="api-auth-label">添加到</label>
            <div className="api-auth-radio-group">
              <label className="api-auth-radio">
                <input
                  type="radio"
                  checked={auth.addTo !== 'query'}
                  onChange={() => onChange({ ...auth, addTo: 'header' })}
                />
                <span>Header</span>
              </label>
              <label className="api-auth-radio">
                <input
                  type="radio"
                  checked={auth.addTo === 'query'}
                  onChange={() => onChange({ ...auth, addTo: 'query' })}
                />
                <span>Query Param</span>
              </label>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

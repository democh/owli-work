/**
 * 请求构建器
 *
 * 包含请求名称、方法选择、URL 输入、发送按钮。
 * 下方为参数 Tab：Params / Headers / Body / Auth / Tests
 */
import { useState, useEffect, useRef, useCallback } from 'react'
import { Send, Save } from 'lucide-react'
import { useApiStore, HTTP_METHODS, METHOD_COLORS } from '@/stores/apiStore'
import { KeyValueEditor } from './KeyValueEditor'
import { BodyEditor } from './BodyEditor'
import { AuthEditor } from './AuthEditor'
import { TestConfigEditor } from './TestConfigEditor'
import { ResponseViewer } from './ResponseViewer'

type RequestTab = 'params' | 'headers' | 'body' | 'auth' | 'tests'

export function RequestBuilder() {
  const editingRequest = useApiStore((s) => s.editingRequest)
  const dirty = useApiStore((s) => s.dirty)
  const executing = useApiStore((s) => s.executing)
  const lastResponse = useApiStore((s) => s.lastResponse)
  const updateRequest = useApiStore((s) => s.updateRequest)
  const saveRequest = useApiStore((s) => s.saveRequest)
  const executeRequest = useApiStore((s) => s.executeRequest)

  const [activeTab, setActiveTab] = useState<RequestTab>('params')

  // 切换请求时重置 Tab
  useEffect(() => {
    setActiveTab('params')
  }, [editingRequest?.id])

  // 响应区域可拖拽调整高度
  const builderRef = useRef<HTMLDivElement>(null)
  const [responseHeight, setResponseHeight] = useState<number | null>(null)

  const handleSplitterMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    const builder = builderRef.current
    if (!builder) return

    const onMove = (ev: MouseEvent) => {
      const rect = builder.getBoundingClientRect()
      const newHeight = rect.bottom - ev.clientY
      const minH = 120
      const maxH = rect.height - 160
      setResponseHeight(Math.max(minH, Math.min(maxH, newHeight)))
    }
    const onUp = () => {
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('mouseup', onUp)
    }
    document.body.style.cursor = 'ns-resize'
    document.body.style.userSelect = 'none'
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  }, [])

  if (!editingRequest) {
    return (
      <div className="api-request-empty">
        <Send size={32} />
        <p>从左侧选择或创建一个请求</p>
      </div>
    )
  }

  const handleSend = () => {
    executeRequest()
  }

  const handleSave = () => {
    saveRequest()
  }

  const paramCount = Object.keys(editingRequest.params || {}).length
  const headerCount = Object.keys(editingRequest.headers || {}).length
  const bodyActive = editingRequest.body?.type && editingRequest.body.type !== 'none'
  const authActive = editingRequest.auth?.type && editingRequest.auth.type !== 'none'
  const testCount = (editingRequest.extractors?.length || 0) + (editingRequest.assertions?.length || 0)

  return (
    <div className="api-request-builder" ref={builderRef}>
      {/* 请求名称 */}
      <input
        className="api-request-name"
        value={editingRequest.name}
        onChange={(e) => updateRequest({ name: e.target.value })}
        placeholder="请求名称"
      />

      {/* 请求行 */}
      <div className="api-request-line">
        <select
          className="api-method-select"
          value={editingRequest.method}
          onChange={(e) => updateRequest({ method: e.target.value as typeof editingRequest.method })}
          style={{ color: METHOD_COLORS[editingRequest.method] }}
        >
          {HTTP_METHODS.map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
        <input
          className="api-url-input"
          value={editingRequest.url}
          onChange={(e) => updateRequest({ url: e.target.value })}
          placeholder="请求 URL，支持 {{variable}} 变量"
          onKeyDown={(e) => { if (e.key === 'Enter' && e.ctrlKey) handleSend() }}
        />
        <button
          className="api-send-btn"
          onClick={handleSend}
          disabled={executing}
        >
          {executing ? '发送中...' : '发送'}
        </button>
        {dirty && (
          <button className="api-save-btn" onClick={handleSave} title="保存">
            <Save size={13} />
          </button>
        )}
      </div>

      {/* 请求参数 Tab */}
      <div className="api-request-tabs">
        <TabButton
          active={activeTab === 'params'}
          onClick={() => setActiveTab('params')}
          label="Params"
          count={paramCount}
        />
        <TabButton
          active={activeTab === 'headers'}
          onClick={() => setActiveTab('headers')}
          label="Headers"
          count={headerCount}
        />
        <TabButton
          active={activeTab === 'body'}
          onClick={() => setActiveTab('body')}
          label="Body"
          highlight={bodyActive}
        />
        <TabButton
          active={activeTab === 'auth'}
          onClick={() => setActiveTab('auth')}
          label="Auth"
          highlight={authActive}
        />
        <TabButton
          active={activeTab === 'tests'}
          onClick={() => setActiveTab('tests')}
          label="Tests"
          count={testCount}
        />
      </div>

      {/* 请求参数内容 */}
      <div className="api-request-content">
        {activeTab === 'params' && (
          <KeyValueEditor
            data={editingRequest.params || {}}
            onChange={(params) => updateRequest({ params })}
            keyPlaceholder="参数名"
            valuePlaceholder="值，支持 {{variable}}"
          />
        )}
        {activeTab === 'headers' && (
          <KeyValueEditor
            data={editingRequest.headers || {}}
            onChange={(headers) => updateRequest({ headers })}
            keyPlaceholder="Header 名"
            valuePlaceholder="值，支持 {{variable}}"
          />
        )}
        {activeTab === 'body' && (
          <BodyEditor
            body={editingRequest.body}
            onChange={(body) => updateRequest({ body })}
          />
        )}
        {activeTab === 'auth' && (
          <AuthEditor
            auth={editingRequest.auth}
            onChange={(auth) => updateRequest({ auth })}
          />
        )}
        {activeTab === 'tests' && (
          <TestConfigEditor
            extractors={editingRequest.extractors || []}
            assertions={editingRequest.assertions || []}
            assertionResults={lastResponse?.assertions}
            onExtractorsChange={(extractors) => updateRequest({ extractors })}
            onAssertionsChange={(assertions) => updateRequest({ assertions })}
          />
        )}
      </div>

      {/* 拖拽分隔条 */}
      <div className="api-resize-splitter" onMouseDown={handleSplitterMouseDown} />

      {/* 响应查看器 */}
      <div
        className="api-response-section"
        style={responseHeight !== null ? { height: responseHeight, maxHeight: 'none' } : undefined}
      >
        <div className="api-response-section-header">
          <span>响应</span>
        </div>
        <ResponseViewer response={lastResponse} executing={executing} />
      </div>
    </div>
  )
}

function TabButton({
  active,
  onClick,
  label,
  count,
  highlight,
}: {
  active: boolean
  onClick: () => void
  label: string
  count?: number
  highlight?: boolean
}) {
  return (
    <button
      className={`api-request-tab ${active ? 'active' : ''} ${highlight ? 'highlight' : ''}`}
      onClick={onClick}
    >
      {label}
      {count !== undefined && count > 0 && (
        <span className="api-tab-count">{count}</span>
      )}
      {highlight && count === undefined && (
        <span className="api-tab-dot" />
      )}
    </button>
  )
}

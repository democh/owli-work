/**
 * 响应查看器
 *
 * 展示请求执行结果：状态码、耗时、响应头、响应体、断言结果。
 * 支持 JSON 格式化高亮和响应体搜索。
 */
import { useState, useMemo } from 'react'
import { CheckCircle, XCircle, AlertCircle, Clock, Copy } from 'lucide-react'
import type { ExecutionResult } from '@/stores/apiStore'

interface ResponseViewerProps {
  response: ExecutionResult | null
  executing: boolean
}

type ResponseTab = 'body' | 'headers' | 'tests'

export function ResponseViewer({ response, executing }: ResponseViewerProps) {
  const [activeTab, setActiveTab] = useState<ResponseTab>('body')

  if (executing) {
    return (
      <div className="api-response-loading">
        <div className="api-spinner" />
        <span>请求中...</span>
      </div>
    )
  }

  if (!response) {
    return (
      <div className="api-response-empty">
        <span>点击「发送」执行请求</span>
      </div>
    )
  }

  const isError = !!response.error
  const statusCode = response.status_code
  const statusClass =
    statusCode === 0 ? 'error' :
    statusCode < 300 ? 'success' :
    statusCode < 400 ? 'redirect' :
    statusCode < 500 ? 'client-error' : 'server-error'

  const allPassed = response.assertions_total > 0 && response.assertions_passed === response.assertions_total

  return (
    <div className="api-response-viewer">
      {/* 响应状态栏 */}
      <div className="api-response-status-bar">
        <div className={`api-response-status ${statusClass}`}>
          {isError ? (
            <>
              <AlertCircle size={14} />
              <span>错误</span>
            </>
          ) : (
            <>
              <CheckCircle size={14} />
              <span>{statusCode} {response.reason}</span>
            </>
          )}
        </div>
        <div className="api-response-meta">
          <Clock size={12} />
          <span>{response.time_ms}ms</span>
        </div>
        {response.assertions_total > 0 && (
          <div className={`api-response-assertions ${allPassed ? 'all-passed' : 'has-failures'}`}>
            {allPassed ? <CheckCircle size={12} /> : <XCircle size={12} />}
            <span>{response.assertions_passed}/{response.assertions_total} 断言通过</span>
          </div>
        )}
        {Object.keys(response.extracted_variables).length > 0 && (
          <div className="api-response-extracted">
            <span>提取 {Object.keys(response.extracted_variables).length} 个变量</span>
          </div>
        )}
      </div>

      {isError && (
        <div className="api-response-error">{response.error}</div>
      )}

      {/* 响应 Tab */}
      <div className="api-response-tabs">
        <button
          className={`api-response-tab ${activeTab === 'body' ? 'active' : ''}`}
          onClick={() => setActiveTab('body')}
        >
          响应体
        </button>
        <button
          className={`api-response-tab ${activeTab === 'headers' ? 'active' : ''}`}
          onClick={() => setActiveTab('headers')}
        >
          响应头 ({Object.keys(response.headers).length})
        </button>
        {response.assertions_total > 0 && (
          <button
            className={`api-response-tab ${activeTab === 'tests' ? 'active' : ''}`}
            onClick={() => setActiveTab('tests')}
          >
            断言 ({response.assertions_passed}/{response.assertions_total})
          </button>
        )}
      </div>

      <div className="api-response-content">
        {activeTab === 'body' && <ResponseBody body={response.body} />}
        {activeTab === 'headers' && <ResponseHeaders headers={response.headers} />}
        {activeTab === 'tests' && <ResponseTests results={response.assertions} />}
      </div>

      {/* 提取变量 */}
      {Object.keys(response.extracted_variables).length > 0 && (
        <div className="api-response-extracted-vars">
          <div className="api-response-extracted-title">提取的变量</div>
          {Object.entries(response.extracted_variables).map(([k, v]) => (
            <div key={k} className="api-response-extracted-item">
              <span className="api-extracted-name">{k}</span>
              <span className="api-extracted-arrow">=</span>
              <span className="api-extracted-value">{v}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function ResponseBody({ body }: { body: string }) {
  const [copied, setCopied] = useState(false)

  const formatted = useMemo(() => {
    if (!body) return ''
    try {
      return JSON.stringify(JSON.parse(body), null, 2)
    } catch {
      return body
    }
  }, [body])

  const handleCopy = () => {
    navigator.clipboard.writeText(formatted || body)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  if (!body) {
    return <div className="api-response-body-empty">响应体为空</div>
  }

  return (
    <div className="api-response-body">
      <button className="api-response-copy" onClick={handleCopy} title="复制">
        <Copy size={12} />
        {copied ? '已复制' : '复制'}
      </button>
      <pre className="api-response-pre">{formatted || body}</pre>
    </div>
  )
}

function ResponseHeaders({ headers }: { headers: Record<string, string> }) {
  const entries = Object.entries(headers)
  if (entries.length === 0) {
    return <div className="api-response-body-empty">无响应头</div>
  }
  return (
    <div className="api-response-headers-list">
      {entries.map(([k, v]) => (
        <div key={k} className="api-response-header-item">
          <span className="api-header-key">{k}:</span>
          <span className="api-header-value">{v}</span>
        </div>
      ))}
    </div>
  )
}

function ResponseTests({ results }: { results: ExecutionResult['assertions'] }) {
  if (!results || results.length === 0) {
    return <div className="api-response-body-empty">无断言</div>
  }
  return (
    <div className="api-response-tests-list">
      {results.map((r) => (
        <div key={r.id} className={`api-test-result ${r.passed ? 'passed' : 'failed'}`}>
          <span className="api-test-result-icon">
            {r.passed ? <CheckCircle size={12} /> : <XCircle size={12} />}
          </span>
          <span className="api-test-result-desc">
            {r.source} {r.path} {r.operator} {r.expected}
          </span>
          {!r.passed && r.error && (
            <span className="api-test-result-error">{r.error}</span>
          )}
        </div>
      ))}
    </div>
  )
}

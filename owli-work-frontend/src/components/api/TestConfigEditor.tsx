/**
 * 测试配置编辑器：变量提取器 + 断言
 *
 * 变量提取器：从响应中提取值到环境变量，供后续请求使用。
 * 断言：验证响应状态码/头/体/耗时是否符合预期。
 */
import { Plus, Trash2, Zap, CheckCircle, XCircle } from 'lucide-react'
import type { VariableExtractor, Assertion } from '@/stores/apiStore'
import type { AssertionResult } from '@/stores/apiStore'

interface TestConfigEditorProps {
  extractors: VariableExtractor[]
  assertions: Assertion[]
  assertionResults?: AssertionResult[]
  onExtractorsChange: (extractors: VariableExtractor[]) => void
  onAssertionsChange: (assertions: Assertion[]) => void
}

const SOURCE_OPTIONS = [
  { value: 'status', label: '状态码' },
  { value: 'header', label: '响应头' },
  { value: 'body_json', label: '响应体(JSON)' },
  { value: 'body_text', label: '响应体(文本)' },
]

const ASSERTION_SOURCE_OPTIONS = [
  ...SOURCE_OPTIONS,
  { value: 'time', label: '耗时(ms)' },
]

const OPERATOR_OPTIONS = [
  { value: 'eq', label: '等于' },
  { value: 'neq', label: '不等于' },
  { value: 'contains', label: '包含' },
  { value: 'not_contains', label: '不包含' },
  { value: 'gt', label: '大于' },
  { value: 'lt', label: '小于' },
  { value: 'exists', label: '存在' },
  { value: 'regex', label: '正则匹配' },
]

function genId() {
  return 'ext_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
}

export function TestConfigEditor({
  extractors,
  assertions,
  assertionResults,
  onExtractorsChange,
  onAssertionsChange,
}: TestConfigEditorProps) {
  const addExtractor = () => {
    onExtractorsChange([
      ...extractors,
      { id: genId(), source: 'body_json', path: '$.data.id', variable_name: 'id' },
    ])
  }

  const updateExtractor = (id: string, patch: Partial<VariableExtractor>) => {
    onExtractorsChange(extractors.map((e) => (e.id === id ? { ...e, ...patch } : e)))
  }

  const removeExtractor = (id: string) => {
    onExtractorsChange(extractors.filter((e) => e.id !== id))
  }

  const addAssertion = () => {
    onAssertionsChange([
      ...assertions,
      { id: genId(), source: 'status', path: '', operator: 'eq', expected: '200' },
    ])
  }

  const updateAssertion = (id: string, patch: Partial<Assertion>) => {
    onAssertionsChange(assertions.map((a) => (a.id === id ? { ...a, ...patch } : a)))
  }

  const removeAssertion = (id: string) => {
    onAssertionsChange(assertions.filter((a) => a.id !== id))
  }

  // 断言结果查找
  const resultMap = new Map(assertionResults?.map((r) => [r.id, r]) || [])

  return (
    <div className="api-test-config">
      {/* 变量提取器 */}
      <div className="api-test-section">
        <div className="api-test-section-header">
          <Zap size={13} />
          <span>变量提取器</span>
          <button className="api-test-add-btn" onClick={addExtractor} title="添加提取器">
            <Plus size={12} />
          </button>
        </div>
        <div className="api-test-section-desc">
          从响应中提取值到变量，供后续请求通过 {'{{variable}}'} 引用
        </div>
        {extractors.map((ext) => (
          <div key={ext.id} className="api-test-row">
            <select
              className="api-test-select"
              value={ext.source}
              onChange={(e) => updateExtractor(ext.id, { source: e.target.value as VariableExtractor['source'] })}
            >
              {SOURCE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
            <input
              className="api-test-input"
              value={ext.path}
              onChange={(e) => updateExtractor(ext.id, { path: e.target.value })}
              placeholder="JSONPath 或 Header 名"
            />
            <span className="api-test-arrow">→</span>
            <input
              className="api-test-input api-test-var-name"
              value={ext.variable_name}
              onChange={(e) => updateExtractor(ext.id, { variable_name: e.target.value })}
              placeholder="变量名"
            />
            <button className="api-test-remove" onClick={() => removeExtractor(ext.id)}>
              <Trash2 size={12} />
            </button>
          </div>
        ))}
        {extractors.length === 0 && (
          <div className="api-test-empty">暂无提取器</div>
        )}
      </div>

      {/* 断言 */}
      <div className="api-test-section">
        <div className="api-test-section-header">
          <CheckCircle size={13} />
          <span>断言</span>
          <button className="api-test-add-btn" onClick={addAssertion} title="添加断言">
            <Plus size={12} />
          </button>
        </div>
        <div className="api-test-section-desc">
          验证响应是否符合预期，不通过将标记为失败
        </div>
        {assertions.map((ast) => {
          const result = resultMap.get(ast.id)
          return (
            <div key={ast.id} className={`api-test-row ${result ? (result.passed ? 'passed' : 'failed') : ''}`}>
              <select
                className="api-test-select"
                value={ast.source}
                onChange={(e) => updateAssertion(ast.id, { source: e.target.value as Assertion['source'] })}
              >
                {ASSERTION_SOURCE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <input
                className="api-test-input"
                value={ast.path}
                onChange={(e) => updateAssertion(ast.id, { path: e.target.value })}
                placeholder="JSONPath / Header 名 / 空"
                disabled={ast.source === 'status' || ast.source === 'time'}
              />
              <select
                className="api-test-select api-test-op"
                value={ast.operator}
                onChange={(e) => updateAssertion(ast.id, { operator: e.target.value as Assertion['operator'] })}
              >
                {OPERATOR_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <input
                className="api-test-input api-test-expected"
                value={ast.expected}
                onChange={(e) => updateAssertion(ast.id, { expected: e.target.value })}
                placeholder="期望值"
                disabled={ast.operator === 'exists'}
              />
              {result && (
                <span className={`api-test-status ${result.passed ? 'ok' : 'fail'}`}>
                  {result.passed ? <CheckCircle size={12} /> : <XCircle size={12} />}
                </span>
              )}
              <button className="api-test-remove" onClick={() => removeAssertion(ast.id)}>
                <Trash2 size={12} />
              </button>
            </div>
          )
        })}
        {assertions.length === 0 && (
          <div className="api-test-empty">暂无断言</div>
        )}
      </div>
    </div>
  )
}

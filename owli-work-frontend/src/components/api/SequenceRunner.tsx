/**
 * 编排执行视图（增强版）
 *
 * 支持：
 * - 编排入参定义与运行时填写
 * - 步骤依赖、条件表达式
 * - 步骤级出入参映射
 * - 错误策略（stop/continue）
 * - 执行结果含跳过原因和条件求值
 */
import { useState } from 'react'
import {
  Play, Plus, Trash2, ChevronUp, ChevronDown, ChevronRight, ChevronDown as ChevronDownIcon,
  CheckCircle, XCircle, SkipForward, Loader2, Settings, Link2, GitBranch,
  ArrowRightCircle, ArrowLeftCircle, AlertTriangle,
} from 'lucide-react'
import { useApiStore, METHOD_COLORS } from '@/stores/apiStore'
import type { SequenceStep, SequenceStepResult, SequenceInput, StepInputMapping, StepOutputMapping } from '@/stores/apiStore'

export function SequenceRunner() {
  const activeProject = useApiStore((s) => s.activeProject)
  const activeSequenceId = useApiStore((s) => s.activeSequenceId)
  const sequenceResults = useApiStore((s) => s.sequenceResults)
  const runningSequence = useApiStore((s) => s.runningSequence)
  const updateSequence = useApiStore((s) => s.updateSequence)
  const runSequence = useApiStore((s) => s.runSequence)

  const [expandedStep, setExpandedStep] = useState<string | null>(null)
  const [configStep, setConfigStep] = useState<string | null>(null)
  const [showInputsPanel, setShowInputsPanel] = useState(false)
  const [showRunDialog, setShowRunDialog] = useState(false)
  const [runInputValues, setRunInputValues] = useState<Record<string, string>>({})

  if (!activeProject) return null

  const sequence = activeProject.sequences.find((s) => s.id === activeSequenceId)
  if (!sequence) {
    return (
      <div className="api-sequence-empty">
        <Play size={32} />
        <p>从左侧选择一个编排</p>
      </div>
    )
  }

  const requests = activeProject.requests
  const steps = sequence.steps || []
  const seqInputs = sequence.inputs || []

  // ── 步骤操作 ──
  const handleAddStep = (requestId: string) => {
    const newStep: SequenceStep = {
      id: 'step_' + Date.now().toString(36),
      request_id: requestId,
      enabled: true,
      variable_overrides: {},
      input_mappings: [],
      output_mappings: [],
      depends_on: [],
      condition: '',
      on_error: 'stop',
    }
    updateSequence(sequence.id, { steps: [...steps, newStep] })
  }

  const handleRemoveStep = (stepId: string) => {
    updateSequence(sequence.id, { steps: steps.filter((s) => s.id !== stepId) })
    // 从其他步骤的 depends_on 中移除
    const newSteps = steps
      .filter((s) => s.id !== stepId)
      .map((s) => ({ ...s, depends_on: (s.depends_on || []).filter((d) => d !== stepId) }))
    updateSequence(sequence.id, { steps: newSteps })
  }

  const handleMoveStep = (index: number, direction: 'up' | 'down') => {
    const newSteps = [...steps]
    const targetIndex = direction === 'up' ? index - 1 : index + 1
    if (targetIndex < 0 || targetIndex >= newSteps.length) return
    ;[newSteps[index], newSteps[targetIndex]] = [newSteps[targetIndex], newSteps[index]]
    updateSequence(sequence.id, { steps: newSteps })
  }

  const handleToggleStep = (stepId: string) => {
    const newSteps = steps.map((s) => (s.id === stepId ? { ...s, enabled: !s.enabled } : s))
    updateSequence(sequence.id, { steps: newSteps })
  }

  const handleStepUpdate = (stepId: string, patch: Partial<SequenceStep>) => {
    const newSteps = steps.map((s) => (s.id === stepId ? { ...s, ...patch } : s))
    updateSequence(sequence.id, { steps: newSteps })
  }

  // ── 入参操作 ──
  const handleAddInput = () => {
    const newInput: SequenceInput = {
      name: 'param_' + (seqInputs.length + 1),
      type: 'string',
      default: '',
      required: false,
      description: '',
    }
    updateSequence(sequence.id, { inputs: [...seqInputs, newInput] })
  }

  const handleInputUpdate = (index: number, patch: Partial<SequenceInput>) => {
    const newInputs = seqInputs.map((inp, i) => (i === index ? { ...inp, ...patch } : inp))
    updateSequence(sequence.id, { inputs: newInputs })
  }

  const handleInputDelete = (index: number) => {
    updateSequence(sequence.id, { inputs: seqInputs.filter((_, i) => i !== index) })
  }

  // ── 执行编排 ──
  const handleRun = () => {
    if (seqInputs.length > 0) {
      // 有入参定义，打开填写对话框
      setRunInputValues(
        Object.fromEntries(seqInputs.map((inp) => [inp.name, inp.default || '']))
      )
      setShowRunDialog(true)
    } else {
      runSequence(sequence.id)
    }
  }

  const handleRunConfirm = () => {
    runSequence(sequence.id, runInputValues)
    setShowRunDialog(false)
  }

  // ── 统计 ──
  const resultMap = new Map(sequenceResults?.map((r) => [r.step_index, r]) || [])
  const passedCount = sequenceResults?.filter((r) => r.result && !r.result.error && r.result.assertions_passed === r.result.assertions_total).length || 0
  const failedCount = sequenceResults?.filter((r) => r.result && (r.result.error || (r.result.assertions_total > 0 && r.result.assertions_passed < r.result.assertions_total))).length || 0
  const skippedCount = sequenceResults?.filter((r) => r.skipped).length || 0

  const usedRequestIds = new Set(steps.map((s) => s.request_id))
  const availableRequests = requests.filter((r) => !usedRequestIds.has(r.id))

  return (
    <div className="api-sequence-runner">
      {/* 编排头 */}
      <div className="api-sequence-header">
        <input
          className="api-sequence-name"
          value={sequence.name}
          onChange={(e) => updateSequence(sequence.id, { name: e.target.value })}
          placeholder="编排名称"
        />
        <button
          className="api-seq-inputs-btn"
          onClick={() => setShowInputsPanel(!showInputsPanel)}
          title="编排入参"
        >
          <GitBranch size={13} />
          入参 ({seqInputs.length})
        </button>
        <select
          className="api-seq-onerror-select"
          value={sequence.on_error || 'stop'}
          onChange={(e) => updateSequence(sequence.id, { on_error: e.target.value as 'stop' | 'continue' })}
          title="全局错误策略"
        >
          <option value="stop">出错停止</option>
          <option value="continue">出错继续</option>
        </select>
        <button
          className="api-sequence-run-btn"
          onClick={handleRun}
          disabled={runningSequence || steps.length === 0}
        >
          {runningSequence ? <Loader2 size={13} className="api-spin" /> : <Play size={13} />}
          {runningSequence ? '执行中...' : '执行编排'}
        </button>
      </div>

      <input
        className="api-sequence-desc"
        value={sequence.description || ''}
        onChange={(e) => updateSequence(sequence.id, { description: e.target.value })}
        placeholder="编排描述（可选）"
      />

      {/* 编排入参面板 */}
      {showInputsPanel && (
        <SequenceInputsEditor
          inputs={seqInputs}
          onAdd={handleAddInput}
          onUpdate={handleInputUpdate}
          onDelete={handleInputDelete}
        />
      )}

      {/* 运行时入参填写对话框 */}
      {showRunDialog && (
        <RunInputsDialog
          inputs={seqInputs}
          values={runInputValues}
          onChange={setRunInputValues}
          onConfirm={handleRunConfirm}
          onCancel={() => setShowRunDialog(false)}
        />
      )}

      {/* 执行统计 */}
      {sequenceResults && (
        <div className="api-sequence-stats">
          <span className="api-stat-item ok"><CheckCircle size={12} /> 通过 {passedCount}</span>
          {failedCount > 0 && <span className="api-stat-item fail"><XCircle size={12} /> 失败 {failedCount}</span>}
          {skippedCount > 0 && <span className="api-stat-item skip"><SkipForward size={12} /> 跳过 {skippedCount}</span>}
          <span className="api-stat-item total">共 {sequenceResults.length} 步</span>
        </div>
      )}

      {/* 步骤列表 */}
      <div className="api-sequence-steps">
        {steps.length === 0 && (
          <div className="api-sequence-no-steps">暂无步骤，从下方添加请求</div>
        )}
        {steps.map((step, index) => {
          const req = requests.find((r) => r.id === step.request_id)
          const result = resultMap.get(index)
          const isExpanded = expandedStep === step.id
          const isConfigOpen = configStep === step.id

          return (
            <div key={step.id} className={`api-sequence-step ${!step.enabled ? 'disabled' : ''}`}>
              <div className="api-step-header">
                <span className="api-step-index">{index + 1}</span>
                {req && (
                  <span className="api-step-method" style={{ color: METHOD_COLORS[req.method] || '#6b7280' }}>
                    {req.method}
                  </span>
                )}
                <span className="api-step-name">{req?.name || '(请求已删除)'}</span>
                {req && <span className="api-step-url">{req.url}</span>}

                {/* 步骤配置标签 */}
                <div className="api-step-badges">
                  {(step.depends_on?.length || 0) > 0 && (
                    <span className="api-step-badge dep" title={`依赖: ${step.depends_on.map((d) => {
                      const depStep = steps.find((s) => s.id === d)
                      const depIdx = steps.findIndex((s) => s.id === d)
                      return depStep ? `#${depIdx + 1}` : d
                    }).join(', ')}`}>
                      <Link2 size={10} /> {step.depends_on.length}
                    </span>
                  )}
                  {step.condition && (
                    <span className="api-step-badge cond" title={`条件: ${step.condition}`}>
                      <GitBranch size={10} /> 条件
                    </span>
                  )}
                  {(step.input_mappings?.length || 0) > 0 && (
                    <span className="api-step-badge in" title={`${step.input_mappings.length} 个入参映射`}>
                      <ArrowRightCircle size={10} /> {step.input_mappings.length}
                    </span>
                  )}
                  {(step.output_mappings?.length || 0) > 0 && (
                    <span className="api-step-badge out" title={`${step.output_mappings.length} 个出参映射`}>
                      <ArrowLeftCircle size={10} /> {step.output_mappings.length}
                    </span>
                  )}
                  {step.on_error === 'continue' && (
                    <span className="api-step-badge continue" title="出错继续">
                      <AlertTriangle size={10} /> 继续
                    </span>
                  )}
                </div>

                <div className="api-step-actions">
                  {result && <StepStatusIcon result={result} />}
                  <button className="api-step-btn" onClick={() => setConfigStep(isConfigOpen ? null : step.id)} title="步骤配置">
                    <Settings size={11} />
                  </button>
                  <button className="api-step-btn" onClick={() => handleToggleStep(step.id)} title={step.enabled ? '禁用' : '启用'}>
                    {step.enabled ? <CheckCircle size={11} /> : <SkipForward size={11} />}
                  </button>
                  <button className="api-step-btn" onClick={() => handleMoveStep(index, 'up')} disabled={index === 0} title="上移">
                    <ChevronUp size={11} />
                  </button>
                  <button className="api-step-btn" onClick={() => handleMoveStep(index, 'down')} disabled={index === steps.length - 1} title="下移">
                    <ChevronDown size={11} />
                  </button>
                  <button className="api-step-btn api-step-del" onClick={() => handleRemoveStep(step.id)} title="删除">
                    <Trash2 size={11} />
                  </button>
                </div>
              </div>

              {/* 跳过原因 */}
              {result?.skipped && result.skip_reason && (
                <div className="api-step-skip-reason">
                  <SkipForward size={11} />
                  {skipReasonText(result.skip_reason)}
                  {result.condition_eval && <span className="api-cond-eval"> — {result.condition_eval}</span>}
                </div>
              )}

              {/* 步骤配置面板 */}
              {isConfigOpen && (
                <StepConfigPanel
                  step={step}
                  steps={steps}
                  onUpdate={(patch) => handleStepUpdate(step.id, patch)}
                />
              )}

              {/* 步骤执行结果 */}
              {result && result.result && (
                <div className="api-step-result">
                  <div
                    className="api-step-result-toggle"
                    onClick={() => setExpandedStep(isExpanded ? null : step.id)}
                  >
                    {isExpanded ? <ChevronDownIcon size={12} /> : <ChevronRight size={12} />}
                    <span className={`api-step-status-code ${result.result.status_code >= 200 && result.result.status_code < 300 ? 'ok' : 'fail'}`}>
                      {result.result.status_code} {result.result.reason}
                    </span>
                    <span className="api-step-time">{result.result.time_ms}ms</span>
                    {result.result.assertions_total > 0 && (
                      <span>{result.result.assertions_passed}/{result.result.assertions_total} 断言</span>
                    )}
                    {Object.keys(result.result.extracted_variables).length > 0 && (
                      <span>提取 {Object.keys(result.result.extracted_variables).length} 变量</span>
                    )}
                  </div>
                  {isExpanded && (
                    <div className="api-step-result-detail">
                      {result.result.error && <div className="api-step-error">{result.result.error}</div>}
                      <pre className="api-step-result-body">{result.result.body}</pre>
                      {Object.keys(result.result.extracted_variables).length > 0 && (
                        <div className="api-step-extracted">
                          {Object.entries(result.result.extracted_variables).map(([k, v]) => (
                            <div key={k} className="api-extracted-item">
                              <span className="api-extracted-name">{k}</span>
                              <span>=</span>
                              <span className="api-extracted-value">{v}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>

      {/* 添加请求到编排 */}
      {availableRequests.length > 0 && (
        <div className="api-sequence-add">
          <Plus size={12} />
          <span>添加请求：</span>
          <select
            className="api-sequence-add-select"
            value=""
            onChange={(e) => { if (e.target.value) handleAddStep(e.target.value) }}
          >
            <option value="">选择请求...</option>
            {availableRequests.map((r) => (
              <option key={r.id} value={r.id}>{r.method} {r.name}</option>
            ))}
          </select>
        </div>
      )}
    </div>
  )
}

// ── 跳过原因文本 ──
function skipReasonText(reason: string): string {
  switch (reason) {
    case 'disabled': return '步骤已禁用'
    case 'dependency_failed': return '依赖步骤未通过'
    case 'condition_false': return '条件不满足'
    case 'previous_step_stopped': return '前置步骤出错停止'
    default: return reason
  }
}

// ── 步骤状态图标 ──
function StepStatusIcon({ result }: { result: SequenceStepResult }) {
  if (result.skipped) {
    return <SkipForward size={12} className="api-step-status-icon skip" />
  }
  if (!result.result) {
    return <XCircle size={12} className="api-step-status-icon fail" />
  }
  if (result.result.error) {
    return <XCircle size={12} className="api-step-status-icon fail" />
  }
  if (result.result.assertions_total > 0 && result.result.assertions_passed < result.result.assertions_total) {
    return <XCircle size={12} className="api-step-status-icon fail" />
  }
  return <CheckCircle size={12} className="api-step-status-icon ok" />
}

// ── 编排入参编辑器 ──
function SequenceInputsEditor({
  inputs, onAdd, onUpdate, onDelete,
}: {
  inputs: SequenceInput[]
  onAdd: () => void
  onUpdate: (index: number, patch: Partial<SequenceInput>) => void
  onDelete: (index: number) => void
}) {
  return (
    <div className="api-seq-inputs-editor">
      <div className="api-seq-inputs-header">
        <span>编排入参定义</span>
        <button className="api-seq-input-add-btn" onClick={onAdd}><Plus size={11} /> 添加入参</button>
      </div>
      {inputs.length === 0 && (
        <div className="api-seq-inputs-empty">暂无入参定义，执行编排时无需填写参数</div>
      )}
      {inputs.map((inp, i) => (
        <div key={i} className="api-seq-input-row">
          <input
            className="api-seq-input-name"
            value={inp.name}
            onChange={(e) => onUpdate(i, { name: e.target.value })}
            placeholder="参数名"
          />
          <select
            className="api-seq-input-type"
            value={inp.type}
            onChange={(e) => onUpdate(i, { type: e.target.value as SequenceInput['type'] })}
          >
            <option value="string">string</option>
            <option value="number">number</option>
            <option value="boolean">boolean</option>
          </select>
          <input
            className="api-seq-input-default"
            value={inp.default}
            onChange={(e) => onUpdate(i, { default: e.target.value })}
            placeholder="默认值"
          />
          <label className="api-seq-input-required">
            <input
              type="checkbox"
              checked={inp.required}
              onChange={(e) => onUpdate(i, { required: e.target.checked })}
            />
            必填
          </label>
          <input
            className="api-seq-input-desc"
            value={inp.description}
            onChange={(e) => onUpdate(i, { description: e.target.value })}
            placeholder="说明"
          />
          <button className="api-seq-input-del" onClick={() => onDelete(i)}>
            <Trash2 size={11} />
          </button>
        </div>
      ))}
    </div>
  )
}

// ── 运行时入参填写对话框 ──
function RunInputsDialog({
  inputs, values, onChange, onConfirm, onCancel,
}: {
  inputs: SequenceInput[]
  values: Record<string, string>
  onChange: (v: Record<string, string>) => void
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <div className="api-run-dialog-overlay" onClick={onCancel}>
      <div className="api-run-dialog" onClick={(e) => e.stopPropagation()}>
        <div className="api-run-dialog-title">填写编排入参</div>
        <div className="api-run-dialog-body">
          {inputs.map((inp) => (
            <div key={inp.name} className="api-run-dialog-field">
              <label className="api-run-dialog-label">
                {inp.name}
                {inp.required && <span className="api-run-dialog-req"> *</span>}
                {inp.description && <span className="api-run-dialog-desc"> — {inp.description}</span>}
              </label>
              <input
                className="api-run-dialog-input"
                type={inp.type === 'number' ? 'number' : 'text'}
                value={values[inp.name] || ''}
                onChange={(e) => onChange({ ...values, [inp.name]: e.target.value })}
                placeholder={inp.default || `输入 ${inp.name}`}
              />
            </div>
          ))}
        </div>
        <div className="api-run-dialog-actions">
          <button className="api-run-dialog-cancel" onClick={onCancel}>取消</button>
          <button className="api-run-dialog-confirm" onClick={onConfirm}>
            <Play size={12} /> 执行
          </button>
        </div>
      </div>
    </div>
  )
}

// ── 步骤配置面板 ──
function StepConfigPanel({
  step, steps, onUpdate,
}: {
  step: SequenceStep
  steps: SequenceStep[]
  onUpdate: (patch: Partial<SequenceStep>) => void
}) {
  return (
    <div className="api-step-config">
      {/* 依赖步骤 */}
      <div className="api-step-config-section">
        <label className="api-step-config-label">
          <Link2 size={12} /> 依赖步骤
        </label>
        <div className="api-step-config-deps">
          {steps.filter((s) => s.id !== step.id).map((s) => {
            const idx = steps.findIndex((st) => st.id === s.id) + 1
            return (
              <label key={s.id} className="api-step-dep-item">
                <input
                  type="checkbox"
                  checked={(step.depends_on || []).includes(s.id)}
                  onChange={(e) => {
                    const deps = new Set(step.depends_on || [])
                    if (e.target.checked) deps.add(s.id)
                    else deps.delete(s.id)
                    onUpdate({ depends_on: Array.from(deps) })
                  }}
                />
                <span className="api-step-dep-label">#{idx}</span>
              </label>
            )
          })}
          {steps.length <= 1 && <span className="api-step-config-hint">无其他步骤可依赖</span>}
        </div>
      </div>

      {/* 执行条件 */}
      <div className="api-step-config-section">
        <label className="api-step-config-label">
          <GitBranch size={12} /> 执行条件
        </label>
        <input
          className="api-step-config-input"
          value={step.condition || ''}
          onChange={(e) => onUpdate({ condition: e.target.value })}
          placeholder='例: {{status_code}} == 200  或  {{token}} != ""  或  {{count}} gt 0'
        />
        <div className="api-step-config-hint">
          支持操作符：== != contains exists gt lt &gt; &lt; &gt;= &lt;= （变量用 {`{{name}}`} 格式）
        </div>
      </div>

      {/* 错误策略 */}
      <div className="api-step-config-section">
        <label className="api-step-config-label">
          <AlertTriangle size={12} /> 错误策略
        </label>
        <select
          className="api-step-config-select"
          value={step.on_error || 'stop'}
          onChange={(e) => onUpdate({ on_error: e.target.value as 'stop' | 'continue' })}
        >
          <option value="stop">出错停止后续步骤</option>
          <option value="continue">出错继续执行</option>
        </select>
      </div>

      {/* 入参映射 */}
      <div className="api-step-config-section">
        <label className="api-step-config-label">
          <ArrowRightCircle size={12} /> 入参映射（从变量池映射到当前步骤）
        </label>
        {(step.input_mappings || []).map((im, i) => (
          <div key={i} className="api-step-mapping-row">
            <input
              className="api-mapping-target"
              value={im.target}
              onChange={(e) => {
                const newMappings = [...(step.input_mappings || [])]
                newMappings[i] = { ...im, target: e.target.value }
                onUpdate({ input_mappings: newMappings })
              }}
              placeholder="目标变量名"
            />
            <span className="api-mapping-arrow">←</span>
            <input
              className="api-mapping-source"
              value={im.source}
              onChange={(e) => {
                const newMappings = [...(step.input_mappings || [])]
                newMappings[i] = { ...im, source: e.target.value }
                onUpdate({ input_mappings: newMappings })
              }}
              placeholder='源表达式，如 {{token}} 或 {{inputs.username}}'
            />
            <button
              className="api-mapping-del"
              onClick={() => {
                const newMappings = (step.input_mappings || []).filter((_, j) => j !== i)
                onUpdate({ input_mappings: newMappings })
              }}
            >
              <Trash2 size={10} />
            </button>
          </div>
        ))}
        <button
          className="api-mapping-add-btn"
          onClick={() => {
            const newMappings = [...(step.input_mappings || []), { target: '', source: '' } as StepInputMapping]
            onUpdate({ input_mappings: newMappings })
          }}
        >
          <Plus size={10} /> 添加入参映射
        </button>
      </div>

      {/* 出参映射 */}
      <div className="api-step-config-section">
        <label className="api-step-config-label">
          <ArrowLeftCircle size={12} /> 出参映射（从当前响应提取到变量池）
        </label>
        {(step.output_mappings || []).map((om, i) => (
          <div key={i} className="api-step-mapping-row">
            <input
              className="api-mapping-target"
              value={om.name}
              onChange={(e) => {
                const newMappings = [...(step.output_mappings || [])]
                newMappings[i] = { ...om, name: e.target.value }
                onUpdate({ output_mappings: newMappings })
              }}
              placeholder="输出变量名"
            />
            <select
              className="api-mapping-source-type"
              value={om.source}
              onChange={(e) => {
                const newMappings = [...(step.output_mappings || [])]
                newMappings[i] = { ...om, source: e.target.value as StepOutputMapping['source'] }
                onUpdate({ output_mappings: newMappings })
              }}
            >
              <option value="body_json">body_json</option>
              <option value="status">status</option>
              <option value="header">header</option>
              <option value="body_text">body_text</option>
            </select>
            <input
              className="api-mapping-source"
              value={om.path}
              onChange={(e) => {
                const newMappings = [...(step.output_mappings || [])]
                newMappings[i] = { ...om, path: e.target.value }
                onUpdate({ output_mappings: newMappings })
              }}
              placeholder="JSONPath 如 $.data.id"
            />
            <button
              className="api-mapping-del"
              onClick={() => {
                const newMappings = (step.output_mappings || []).filter((_, j) => j !== i)
                onUpdate({ output_mappings: newMappings })
              }}
            >
              <Trash2 size={10} />
            </button>
          </div>
        ))}
        <button
          className="api-mapping-add-btn"
          onClick={() => {
            const newMappings = [...(step.output_mappings || []), { name: '', source: 'body_json', path: '' } as StepOutputMapping]
            onUpdate({ output_mappings: newMappings })
          }}
        >
          <Plus size={10} /> 添加出参映射
        </button>
      </div>
    </div>
  )
}

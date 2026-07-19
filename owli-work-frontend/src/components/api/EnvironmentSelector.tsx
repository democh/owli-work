/**
 * 环境选择器
 *
 * 环境下拉选择 + 变量编辑弹窗。
 * 位于 ApiPanel 顶栏。
 */
import { useState } from 'react'
import { Globe, Settings2, Plus, Trash2, X } from 'lucide-react'
import { useApiStore } from '@/stores/apiStore'
import { KeyValueEditor } from './KeyValueEditor'

export function EnvironmentSelector() {
  const activeProject = useApiStore((s) => s.activeProject)
  const activeEnvironmentId = useApiStore((s) => s.activeEnvironmentId)
  const setActiveEnvironment = useApiStore((s) => s.setActiveEnvironment)
  const addEnvironment = useApiStore((s) => s.addEnvironment)
  const updateEnvironment = useApiStore((s) => s.updateEnvironment)
  const deleteEnvironment = useApiStore((s) => s.deleteEnvironment)

  const [showEditor, setShowEditor] = useState(false)
  const [editingEnvId, setEditingEnvId] = useState<string | null>(null)
  const [newEnvName, setNewEnvName] = useState('')

  if (!activeProject) return null

  const environments = activeProject.environments || []

  const handleAddEnv = () => {
    if (!newEnvName.trim()) return
    addEnvironment(newEnvName.trim())
    setNewEnvName('')
  }

  const editingEnv = environments.find((e) => e.id === editingEnvId)

  return (
    <div className="api-env-selector">
      <Globe size={12} />
      <select
        className="api-env-select"
        value={activeEnvironmentId || ''}
        onChange={(e) => setActiveEnvironment(e.target.value || null)}
      >
        <option value="">无环境</option>
        {environments.map((env) => (
          <option key={env.id} value={env.id}>{env.name}</option>
        ))}
      </select>
      <button
        className="api-env-settings"
        onClick={() => setShowEditor(!showEditor)}
        title="环境管理"
      >
        <Settings2 size={12} />
      </button>

      {showEditor && (
        <div className="api-env-editor-popover">
          <div className="api-env-editor-header">
            <span>环境管理</span>
            <button onClick={() => setShowEditor(false)}>
              <X size={12} />
            </button>
          </div>

          {/* 添加新环境 */}
          <div className="api-env-add-row">
            <input
              className="api-env-name-input"
              value={newEnvName}
              onChange={(e) => setNewEnvName(e.target.value)}
              placeholder="环境名称（如 dev/staging/prod）"
              onKeyDown={(e) => { if (e.key === 'Enter') handleAddEnv() }}
            />
            <button className="api-env-add-btn" onClick={handleAddEnv} disabled={!newEnvName.trim()}>
              <Plus size={12} />
            </button>
          </div>

          {/* 环境列表 */}
          {environments.map((env) => (
            <div key={env.id} className="api-env-item">
              <div className="api-env-item-header">
                <span
                  className={`api-env-item-name ${env.id === editingEnvId ? 'active' : ''}`}
                  onClick={() => setEditingEnvId(editingEnvId === env.id ? null : env.id)}
                >
                  {env.name}
                </span>
                <button
                  className="api-env-item-del"
                  onClick={() => {
                    deleteEnvironment(env.id)
                    if (editingEnvId === env.id) setEditingEnvId(null)
                  }}
                >
                  <Trash2 size={11} />
                </button>
              </div>
              {editingEnvId === env.id && editingEnv && (
                <div className="api-env-item-vars">
                  <KeyValueEditor
                    data={editingEnv.variables || {}}
                    onChange={(variables) => updateEnvironment(env.id, { variables })}
                    keyPlaceholder="变量名"
                    valuePlaceholder="值"
                  />
                </div>
              )}
            </div>
          ))}

          {environments.length === 0 && (
            <div className="api-env-empty">暂无环境，添加一个开始</div>
          )}
        </div>
      )}
    </div>
  )
}

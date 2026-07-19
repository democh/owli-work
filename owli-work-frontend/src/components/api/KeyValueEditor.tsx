/**
 * 通用 Key-Value 表格编辑器
 *
 * 复用于 headers、params、环境变量编辑。
 * 支持添加/删除/编辑行。
 */
import { Plus, Trash2, GripVertical } from 'lucide-react'
import { useState } from 'react'

interface KeyValueEditorProps {
  data: Record<string, string>
  onChange: (data: Record<string, string>) => void
  keyPlaceholder?: string
  valuePlaceholder?: string
  keyLabel?: string
  valueLabel?: string
  maxHeight?: string
}

export function KeyValueEditor({
  data,
  onChange,
  keyPlaceholder = 'Key',
  valuePlaceholder = 'Value',
  keyLabel: _keyLabel = 'Key',
  valueLabel: _valueLabel = 'Value',
  maxHeight,
}: KeyValueEditorProps) {
  const [newKey, setNewKey] = useState('')
  const [newValue, setNewValue] = useState('')

  const entries = Object.entries(data)

  const handleAdd = () => {
    if (!newKey.trim()) return
    onChange({ ...data, [newKey.trim()]: newValue })
    setNewKey('')
    setNewValue('')
  }

  const handleUpdate = (oldKey: string, field: 'key' | 'value', val: string) => {
    const filtered = Object.entries(data).filter(([k]) => k !== oldKey)
    if (field === 'key') {
      onChange({ ...Object.fromEntries(filtered), [val]: data[oldKey] })
    } else {
      onChange({ ...data, [oldKey]: val })
    }
  }

  const handleDelete = (key: string) => {
    const filtered = { ...data }
    delete filtered[key]
    onChange(filtered)
  }

  return (
    <div className="api-kv-editor" style={maxHeight ? { maxHeight, overflowY: 'auto' } : undefined}>
      {entries.length === 0 && !newKey && (
        <div className="api-kv-empty">暂无数据，添加一行开始</div>
      )}
      {entries.map(([key, value]) => (
        <div key={key} className="api-kv-row">
          <GripVertical size={12} className="api-kv-grip" />
          <input
            className="api-kv-input api-kv-key"
            value={key}
            placeholder={keyPlaceholder}
            onChange={(e) => handleUpdate(key, 'key', e.target.value)}
          />
          <input
            className="api-kv-input api-kv-value"
            value={value}
            placeholder={valuePlaceholder}
            onChange={(e) => handleUpdate(key, 'value', e.target.value)}
          />
          <button
            className="api-kv-delete"
            onClick={() => handleDelete(key)}
            title="删除"
          >
            <Trash2 size={12} />
          </button>
        </div>
      ))}
      <div className="api-kv-row api-kv-new">
        <Plus size={12} className="api-kv-grip" />
        <input
          className="api-kv-input api-kv-key"
          value={newKey}
          placeholder={keyPlaceholder}
          onChange={(e) => setNewKey(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') handleAdd() }}
        />
        <input
          className="api-kv-input api-kv-value"
          value={newValue}
          placeholder={valuePlaceholder}
          onChange={(e) => setNewValue(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') handleAdd() }}
        />
        <button
          className="api-kv-add-btn"
          onClick={handleAdd}
          disabled={!newKey.trim()}
          title="添加"
        >
          <Plus size={12} />
        </button>
      </div>
    </div>
  )
}

/**
 * 可视化建表向导
 *
 * 功能：
 * - 表名输入
 * - 列编辑器：每行定义一列（名称/类型/主键/自增/非空/唯一/默认值）
 * - 实时 SQL 预览
 * - 执行建表
 */
import { useState, useCallback, useMemo } from 'react'
import { Plus, Trash2, X, Play, Code } from 'lucide-react'
import { useDatabaseStore } from '@/stores/databaseStore'
import type { ColumnDef } from '@/stores/databaseStore'

const COLUMN_TYPES = [
  'INTEGER', 'TEXT', 'REAL', 'BLOB', 'NUMERIC',
  'DATE', 'DATETIME', 'VARCHAR(255)', 'BOOLEAN',
]

function createDefaultColumn(): ColumnDef {
  return {
    name: '',
    type: 'TEXT',
    primary_key: false,
    autoincrement: false,
    nullable: true,
    default: '',
    unique: false,
  }
}

function generateSQL(tableName: string, columns: ColumnDef[]): string {
  if (!tableName.trim() || columns.length === 0) return ''
  const colDefs = columns
    .filter((c) => c.name.trim())
    .map((col) => {
      const parts = [col.name, col.type]
      if (col.primary_key) {
        parts.push('PRIMARY KEY')
        if (col.autoincrement) parts.push('AUTOINCREMENT')
      }
      if (!col.nullable) parts.push('NOT NULL')
      if (col.unique) parts.push('UNIQUE')
      if (col.default && col.default.trim()) {
        const upper = col.default.toUpperCase()
        if (['CURRENT_TIMESTAMP', 'CURRENT_DATE', 'CURRENT_TIME', 'NULL', 'TRUE', 'FALSE'].includes(upper)) {
          parts.push(`DEFAULT ${col.default}`)
        } else {
          parts.push(`DEFAULT '${col.default}'`)
        }
      }
      return parts.join(' ')
    })
  if (colDefs.length === 0) return ''
  return `CREATE TABLE ${tableName} (\n  ${colDefs.join(',\n  ')}\n);`
}

interface TableDesignerProps {
  onClose: () => void
}

export function TableDesigner({ onClose }: TableDesignerProps) {
  const createTable = useDatabaseStore((s) => s.createTable)
  const loading = useDatabaseStore((s) => s.loading)
  const [tableName, setTableName] = useState('')
  const [columns, setColumns] = useState<ColumnDef[]>([
    { ...createDefaultColumn(), name: 'id', type: 'INTEGER', primary_key: true, autoincrement: true, nullable: false },
    { ...createDefaultColumn(), name: 'name', type: 'TEXT', nullable: false },
  ])
  const [error, setError] = useState<string | null>(null)

  const sqlPreview = useMemo(() => generateSQL(tableName, columns), [tableName, columns])

  const updateColumn = useCallback((index: number, field: keyof ColumnDef, value: string | boolean) => {
    setColumns((prev) => {
      const next = [...prev]
      next[index] = { ...next[index], [field]: value }
      // 主键列默认非空
      if (field === 'primary_key' && value === true) {
        next[index].nullable = false
      }
      // autoincrement 仅对整数主键有意义
      if (field === 'autoincrement' && value === true) {
        next[index].primary_key = true
        next[index].type = 'INTEGER'
        next[index].nullable = false
      }
      return next
    })
  }, [])

  const addColumn = useCallback(() => {
    setColumns((prev) => [...prev, createDefaultColumn()])
  }, [])

  const removeColumn = useCallback((index: number) => {
    setColumns((prev) => prev.filter((_, i) => i !== index))
  }, [])

  const handleCreate = useCallback(async () => {
    setError(null)
    if (!tableName.trim()) {
      setError('请输入表名')
      return
    }
    const validColumns = columns.filter((c) => c.name.trim())
    if (validColumns.length === 0) {
      setError('至少需要一列')
      return
    }
    const success = await createTable(tableName.trim(), validColumns)
    if (success) {
      onClose()
    }
  }, [tableName, columns, createTable, onClose])

  return (
    <div className="table-designer-overlay" onClick={onClose}>
      <div className="table-designer-dialog" onClick={(e) => e.stopPropagation()}>
        {/* 头部 */}
        <div className="table-designer-header">
          <span className="table-designer-title">
            <Code size={16} />
            <span>可视化建表</span>
          </span>
          <button className="table-designer-close" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        {/* 表名 */}
        <div className="table-designer-table-name">
          <label>表名</label>
          <input
            type="text"
            value={tableName}
            onChange={(e) => setTableName(e.target.value)}
            placeholder="如 users, orders, products"
            className="table-designer-name-input"
            autoFocus
          />
        </div>

        {/* 列编辑器 */}
        <div className="table-designer-columns">
          <div className="table-designer-columns-header">
            <span className="col-h-name">列名</span>
            <span className="col-h-type">类型</span>
            <span className="col-h-pk">主键</span>
            <span className="col-h-ai">自增</span>
            <span className="col-h-nn">非空</span>
            <span className="col-h-uq">唯一</span>
            <span className="col-h-def">默认值</span>
            <span className="col-h-op"></span>
          </div>
          {columns.map((col, i) => (
            <div key={i} className="table-designer-column-row">
              <input
                type="text"
                value={col.name}
                onChange={(e) => updateColumn(i, 'name', e.target.value)}
                placeholder="column_name"
                className="col-input name"
              />
              <select
                value={col.type}
                onChange={(e) => updateColumn(i, 'type', e.target.value)}
                className="col-select"
              >
                {COLUMN_TYPES.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
              <input
                type="checkbox"
                checked={col.primary_key}
                onChange={(e) => updateColumn(i, 'primary_key', e.target.checked)}
                className="col-checkbox"
              />
              <input
                type="checkbox"
                checked={col.autoincrement}
                onChange={(e) => updateColumn(i, 'autoincrement', e.target.checked)}
                className="col-checkbox"
                disabled={!col.primary_key || col.type !== 'INTEGER'}
              />
              <input
                type="checkbox"
                checked={!col.nullable}
                onChange={(e) => updateColumn(i, 'nullable', !e.target.checked)}
                className="col-checkbox"
              />
              <input
                type="checkbox"
                checked={col.unique}
                onChange={(e) => updateColumn(i, 'unique', e.target.checked)}
                className="col-checkbox"
              />
              <input
                type="text"
                value={col.default}
                onChange={(e) => updateColumn(i, 'default', e.target.value)}
                placeholder="无"
                className="col-input default"
              />
              <button
                className="col-delete-btn"
                onClick={() => removeColumn(i)}
                title="删除列"
                disabled={columns.length <= 1}
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))}
          <button className="table-designer-add-col" onClick={addColumn}>
            <Plus size={12} />
            <span>添加列</span>
          </button>
        </div>

        {/* SQL 预览 */}
        {sqlPreview && (
          <div className="table-designer-sql-preview">
            <div className="table-designer-sql-label">SQL 预览</div>
            <pre className="table-designer-sql-code">{sqlPreview}</pre>
          </div>
        )}

        {/* 错误提示 */}
        {error && <div className="table-designer-error">{error}</div>}

        {/* 操作按钮 */}
        <div className="table-designer-actions">
          <button className="table-designer-btn cancel" onClick={onClose}>
            取消
          </button>
          <button
            className="table-designer-btn confirm"
            onClick={handleCreate}
            disabled={loading || !tableName.trim()}
          >
            <Play size={14} />
            <span>{loading ? '创建中...' : '执行建表'}</span>
          </button>
        </div>
      </div>
    </div>
  )
}

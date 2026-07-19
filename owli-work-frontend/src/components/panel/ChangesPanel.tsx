/**
 * Changes 汇总面板
 *
 * 实时显示本轮对话中 Agent 修改的所有文件：
 * - 每个文件显示操作类型（新建/编辑）+ 文件名 + +/- 行数
 * - 点击可在编辑器中打开
 * - 支持一键查看 git diff
 * - 可折叠/展开，默认收起
 */
import { useState } from 'react'
import { create } from 'zustand'
import { useEditorStore } from '@/stores/editorStore'
import { FilePlus, FilePen, Trash2, GitCompare, ArrowUp, ArrowDown, ChevronDown, ChevronRight, X } from 'lucide-react'

export interface FileChangeRecord {
  path: string
  operation: 'create' | 'edit' | 'delete'
  additions: number
  deletions: number
  timestamp: number
}

interface ChangesStore {
  changes: FileChangeRecord[]
  addChange: (change: Omit<FileChangeRecord, 'timestamp'>) => void
  clear: () => void
}

export const useChangesStore = create<ChangesStore>((set) => ({
  changes: [],
  addChange: (change) =>
    set((state) => {
      // 同一文件合并（累加行数）
      const existing = state.changes.find((c) => c.path === change.path)
      if (existing) {
        return {
          changes: state.changes.map((c) =>
            c.path === change.path
              ? {
                  ...c,
                  additions: c.additions + change.additions,
                  deletions: c.deletions + change.deletions,
                  operation: change.operation,
                  timestamp: Date.now(),
                }
              : c,
          ),
        }
      }
      return { changes: [...state.changes, { ...change, timestamp: Date.now() }] }
    }),
  clear: () => set({ changes: [] }),
}))

function basename(path: string): string {
  const parts = path.replace(/\\/g, '/').split('/')
  return parts[parts.length - 1] || path
}

function dirname(path: string): string {
  const parts = path.replace(/\\/g, '/').split('/')
  if (parts.length <= 1) return ''
  parts.pop()
  return parts.slice(-2).join('/')
}

export function ChangesPanel() {
  const changes = useChangesStore((s) => s.changes)
  const clearChanges = useChangesStore((s) => s.clear)
  const [collapsed, setCollapsed] = useState(true)

  if (changes.length === 0) return null

  const totalAdded = changes.reduce((a, c) => a + c.additions, 0)
  const totalDeleted = changes.reduce((a, c) => a + c.deletions, 0)

  return (
    <div className={`changes-panel${collapsed ? ' collapsed' : ''}`}>
      <div className="changes-panel-header" onClick={() => setCollapsed(!collapsed)}>
        <span className="changes-toggle-icon">
          {collapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
        </span>
        <GitCompare size={14} />
        <span className="changes-panel-title">Changes</span>
        <span className="changes-panel-stats">
          {changes.length} 文件
          {totalAdded > 0 && <span className="changes-stat-add">+{totalAdded}</span>}
          {totalDeleted > 0 && <span className="changes-stat-del">-{totalDeleted}</span>}
        </span>
        <button
          className="changes-clear-btn"
          onClick={(e) => { e.stopPropagation(); clearChanges(); }}
          title="清空变更列表"
        >
          <X size={13} />
        </button>
      </div>
      {!collapsed && (
        <div className="changes-panel-list">
          {changes.map((c) => (
            <div
              key={c.path}
              className="changes-panel-item"
              onClick={() => {
                const editorType = /\.(md|markdown)$/i.test(c.path) ? 'md' : 'code'
                useEditorStore.getState().openFileForAgent(c.path, editorType, { diff: true })
              }}
              title={c.path}
            >
              <span className="changes-item-icon">
                {c.operation === 'create' ? (
                  <FilePlus size={13} />
                ) : c.operation === 'delete' ? (
                  <Trash2 size={13} />
                ) : (
                  <FilePen size={13} />
                )}
              </span>
              <span className="changes-item-name">{basename(c.path)}</span>
              <span className="changes-item-dir">{dirname(c.path)}</span>
              <span className="changes-item-stats">
                {c.additions > 0 && (
                  <span className="changes-item-add">
                    <ArrowUp size={10} />{c.additions}
                  </span>
                )}
                {c.deletions > 0 && (
                  <span className="changes-item-del">
                    <ArrowDown size={10} />{c.deletions}
                  </span>
                )}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * SQL 编辑器（Monaco Editor + SQL 语言）
 *
 * 功能：
 * - SQL 语法高亮
 * - Ctrl/Cmd+Enter 执行查询
 * - 查询历史下拉（最近 10 条，localStorage 持久化）
 * - 可复用 vs-light-custom 主题
 */
import { useRef, useCallback, useState, useEffect } from 'react'
import Editor, { type OnMount, type BeforeMount } from '@monaco-editor/react'
import { Play, Trash2, History } from 'lucide-react'
import { SQL_THEME, SQL_THEME_NAME } from '@/lib/editorTheme'

interface SQLEditorProps {
  value: string
  onChange: (value: string) => void
  onExecute: () => void
  loading: boolean
}

const HISTORY_KEY = 'owli-sql-history'
const MAX_HISTORY = 10

function loadHistory(): string[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY)
    if (raw) return JSON.parse(raw)
  } catch { /* ignore */ }
  return []
}

function saveHistory(sql: string) {
  const history = loadHistory()
  const filtered = history.filter(s => s !== sql)
  filtered.unshift(sql)
  const trimmed = filtered.slice(0, MAX_HISTORY)
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(trimmed))
  } catch { /* ignore */ }
}

export function SQLEditor({ value, onChange, onExecute, loading }: SQLEditorProps) {
  const editorRef = useRef<Parameters<OnMount>[0] | null>(null)
  const onExecuteRef = useRef(onExecute)
  onExecuteRef.current = onExecute
  const [showHistory, setShowHistory] = useState(false)
  const historyRef = useRef<HTMLDivElement>(null)

  // 点击外部关闭历史下拉
  useEffect(() => {
    if (!showHistory) return
    const handleClickOutside = (e: MouseEvent) => {
      if (historyRef.current && !historyRef.current.contains(e.target as Node)) {
        setShowHistory(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [showHistory])

  const handleBeforeMount: BeforeMount = useCallback((monaco) => {
    try {
      monaco.editor.defineTheme(SQL_THEME_NAME, SQL_THEME)
    } catch {
      // 主题已定义时忽略错误
    }
  }, [])

  const handleMount: OnMount = useCallback((editor, monaco) => {
    editorRef.current = editor

    // Ctrl/Cmd+Enter 执行查询
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => {
      onExecuteRef.current()
    })

    try {
      monaco.editor.defineTheme(SQL_THEME_NAME, SQL_THEME)
    } catch {
      // ignore
    }
    monaco.editor.setTheme(SQL_THEME_NAME)
  }, [])

  const handleExecute = () => {
    if (value.trim() && !loading) {
      saveHistory(value.trim())
      onExecute()
    }
  }

  return (
    <div className="db-sql-editor">
      <div className="db-sql-toolbar">
        <button
          className="db-sql-btn execute"
          onClick={handleExecute}
          disabled={loading || !value.trim()}
          title="执行 (Ctrl/Cmd+Enter)"
        >
          <Play size={14} />
          <span>{loading ? '执行中...' : '执行'}</span>
        </button>
        <button
          className="db-sql-btn"
          onClick={() => onChange('')}
          title="清空"
        >
          <Trash2 size={14} />
        </button>
        <div className="db-sql-history-wrapper" ref={historyRef}>
          <button
            className="db-sql-btn"
            onClick={() => setShowHistory(!showHistory)}
            title="查询历史"
          >
            <History size={14} />
          </button>
          {showHistory && (() => {
            const history = loadHistory()
            return (
              <div className="db-sql-history-dropdown">
                {history.length === 0 ? (
                  <div className="db-sql-history-empty">暂无历史</div>
                ) : (
                  history.map((sql, i) => (
                    <div
                      key={i}
                      className="db-sql-history-item"
                      onClick={() => {
                        onChange(sql)
                        setShowHistory(false)
                      }}
                    >
                      {sql.length > 60 ? sql.slice(0, 60) + '...' : sql}
                    </div>
                  ))
                )}
              </div>
            )
          })()}
        </div>
      </div>
      <div className="db-sql-editor-container">
        <Editor
          language="sql"
          value={value}
          theme={SQL_THEME_NAME}
          beforeMount={handleBeforeMount}
          onMount={handleMount}
          onChange={(val) => {
            if (val !== undefined) onChange(val)
          }}
          options={{
            fontSize: 13,
            fontFamily: "'JetBrains Mono', 'Fira Code', Menlo, Monaco, monospace",
            lineHeight: 1.5,
            minimap: { enabled: false },
            scrollBeyondLastLine: false,
            wordWrap: 'on',
            padding: { top: 8, bottom: 8 },
            scrollbar: { verticalScrollbarSize: 10, horizontalScrollbarSize: 10 },
            automaticLayout: true,
          }}
        />
      </div>
    </div>
  )
}

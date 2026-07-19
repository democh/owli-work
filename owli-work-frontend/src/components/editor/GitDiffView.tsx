/**
 * Git Diff 视图组件（Monaco DiffEditor）
 *
 * 显示文件当前内容与 git HEAD 版本之间的差异。
 * 支持 inline / side-by-side 两种模式切换。
 */
import { useEffect, useRef, useCallback, useState } from 'react'
import { DiffEditor, type BeforeMount } from '@monaco-editor/react'
import type { DiffOnMount } from '@monaco-editor/react'
import { CODE_THEME, CODE_THEME_NAME } from '@/lib/editorTheme'
import { Columns, Rows, ArrowUp, ArrowDown } from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

interface GitDiffViewProps {
  path: string
  language: string
  visible: boolean
}

interface DiffData {
  original: string
  modified: string
  diff: string
  has_changes: boolean
  is_new?: boolean
  error?: string
}

/** 从 unified diff 文本解析行级增删统计。 */
function parseDiffLineStats(diffText: string): { added: number; deleted: number } {
  let added = 0
  let deleted = 0
  for (const line of diffText.split('\n')) {
    if (line.startsWith('+') && !line.startsWith('+++')) added++
    else if (line.startsWith('-') && !line.startsWith('---')) deleted++
  }
  return { added, deleted }
}

export function GitDiffView({ path, language, visible }: GitDiffViewProps) {
  const [diffData, setDiffData] = useState<DiffData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [renderSideBySide, setRenderSideBySide] = useState(true)
  const containerRef = useRef<HTMLDivElement>(null)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const editorRef = useRef<any>(null)

  // 加载 diff 数据
  useEffect(() => {
    if (!visible || !path) return
    let cancelled = false
    setLoading(true)
    setError(null)

    fetch(`${API_BASE}/api/file/git-diff?path=${encodeURIComponent(path)}`)
      .then(r => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then(data => {
        if (!cancelled) {
          setDiffData(data)
          setLoading(false)
          if (data.error) setError(data.error)
          // 新增/未跟踪文件左侧无原始内容，并排模式会出现空白对角填充侧，
          // 默认使用内联模式单栏展示新增内容，更清晰易读。
          if (data.is_new) setRenderSideBySide(false)
        }
      })
      .catch(e => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : String(e))
          setLoading(false)
        }
      })

    return () => { cancelled = true }
  }, [path, visible])

  const handleBeforeMount: BeforeMount = useCallback((monaco) => {
    try { monaco.editor.defineTheme(CODE_THEME_NAME, CODE_THEME) } catch {}
  }, [])

  const handleMount: DiffOnMount = useCallback((editor) => {
    editorRef.current = editor
    requestAnimationFrame(() => {
      try { editor.layout() } catch {}
    })
  }, [])

  // 可见时重新 layout
  useEffect(() => {
    if (visible && editorRef.current) {
      const timer = setTimeout(() => {
        try { editorRef.current?.layout() } catch {}
      }, 50)
      return () => clearTimeout(timer)
    }
  }, [visible])

  // ResizeObserver
  useEffect(() => {
    if (!containerRef.current) return
    const ro = new ResizeObserver(() => {
      if (editorRef.current && containerRef.current?.offsetParent) {
        try { editorRef.current.layout() } catch {}
      }
    })
    ro.observe(containerRef.current)
    return () => ro.disconnect()
  }, [])

  if (!visible) {
    return <div ref={containerRef} style={{ display: 'none' }} />
  }

  if (loading) {
    return (
      <div className="git-diff-view" ref={containerRef}>
        <div className="git-diff-loading">
          <div className="editor-loading">
            <div className="editor-skeleton">
              <div className="editor-skeleton-line" />
              <div className="editor-skeleton-line short" />
              <div className="editor-skeleton-line" />
            </div>
          </div>
          <span>加载 git diff...</span>
        </div>
      </div>
    )
  }

  if (error && !diffData) {
    return (
      <div className="git-diff-view" ref={containerRef}>
        <div className="git-diff-error">
          <span>无法获取 git diff: {error}</span>
        </div>
      </div>
    )
  }

  if (diffData && !diffData.has_changes && !diffData.is_new) {
    return (
      <div className="git-diff-view" ref={containerRef}>
        <div className="git-diff-toolbar">
          <span className="git-diff-info">与 HEAD 一致，无变更</span>
        </div>
      </div>
    )
  }

  return (
    <div className="git-diff-view" ref={containerRef}>
      {/* 工具栏 */}
      <div className="git-diff-toolbar">
        <span className="git-diff-info">
          {diffData?.is_new ? '新增文件（未跟踪）' : '与 HEAD 的差异'}
        </span>
        {/* diff 行级统计 */}
        {diffData?.diff && (() => {
          const stats = parseDiffLineStats(diffData.diff)
          return (
            <span className="git-diff-stats">
              <span className="git-diff-stat-added" title="新增行数">
                <ArrowUp size={11} />{stats.added}
              </span>
              {stats.deleted > 0 && (
                <span className="git-diff-stat-deleted" title="删除行数">
                  <ArrowDown size={11} />{stats.deleted}
                </span>
              )}
            </span>
          )
        })()}
        <div className="git-diff-actions">
          <button
            className={`git-diff-mode-btn ${renderSideBySide ? 'active' : ''}`}
            onClick={() => setRenderSideBySide(true)}
            title="并排对比"
          >
            <Columns size={13} />
          </button>
          <button
            className={`git-diff-mode-btn ${!renderSideBySide ? 'active' : ''}`}
            onClick={() => setRenderSideBySide(false)}
            title="内联对比"
          >
            <Rows size={13} />
          </button>
        </div>
      </div>
      {/* Monaco DiffEditor */}
      <div className="git-diff-editor">
        <DiffEditor
          language={language || 'plaintext'}
          original={diffData?.original ?? ''}
          modified={diffData?.modified ?? ''}
          theme={CODE_THEME_NAME}
          beforeMount={handleBeforeMount}
          onMount={handleMount}
          options={{
            readOnly: true,
            fontSize: 13,
            fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', Menlo, Monaco, monospace",
            lineHeight: 1.5,
            renderSideBySide,
            minimap: { enabled: false },
            scrollBeyondLastLine: false,
            originalEditable: false,
            enableSplitViewResizing: true,
            padding: { top: 8, bottom: 8 },
            scrollbar: {
              verticalScrollbarSize: 10,
              horizontalScrollbarSize: 10,
            },
            bracketPairColorization: { enabled: true },
          }}
        />
      </div>
    </div>
  )
}

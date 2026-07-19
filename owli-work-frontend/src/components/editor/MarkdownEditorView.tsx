/**
 * Markdown 编辑器视图（分屏编辑 + 实时预览）
 *
 * 布局模式：
 * - split: 左侧 Monaco 编辑，右侧 MarkdownContent 实时预览，可拖拽调整比例
 * - single: 单视图，可切换编辑/预览
 *
 * 关键设计：
 * - 内容防抖更新（300ms 延迟），避免频繁渲染
 * - 复用 MarkdownContent 组件（ECharts/Mermaid/KaTeX 等全功能）
 * - Ctrl/Cmd+S 快捷键保存
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import Editor, { type OnMount, type BeforeMount } from '@monaco-editor/react'
import { MarkdownContent } from '@/components/chat/MarkdownContent'
import { MD_THEME, MD_THEME_NAME } from '@/lib/editorTheme'

export type EditorLayoutMode = 'split' | 'single'
export type SingleView = 'edit' | 'preview'

interface MarkdownEditorViewProps {
  path: string
  content: string
  visible: boolean
  loading: boolean
  layoutMode: EditorLayoutMode
  singleView: SingleView
  onChange: (content: string) => void
  onSave: () => void
}

export function MarkdownEditorView({
  path: _path,
  content,
  visible,
  loading,
  layoutMode,
  singleView,
  onChange,
  onSave,
}: MarkdownEditorViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const editorRef = useRef<Parameters<OnMount>[0] | null>(null)
  const onSaveRef = useRef(onSave)
  onSaveRef.current = onSave
  const splitRef = useRef<HTMLDivElement>(null)
  const [splitRatio, setSplitRatio] = useState(0.5)
  const [previewContent, setPreviewContent] = useState(content)

  // 防抖更新预览内容
  useEffect(() => {
    const timer = setTimeout(() => {
      setPreviewContent(content)
    }, 300)
    return () => clearTimeout(timer)
  }, [content])

  const handleBeforeMount: BeforeMount = useCallback((monaco) => {
    try {
      monaco.editor.defineTheme(MD_THEME_NAME, MD_THEME)
    } catch {
      // 主题已定义时忽略错误
    }
  }, [])

  const handleEditorMount: OnMount = useCallback((editor, monaco) => {
    editorRef.current = editor
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      onSaveRef.current()
    })
    try {
      monaco.editor.defineTheme(MD_THEME_NAME, MD_THEME)
    } catch {
      // ignore
    }
    monaco.editor.setTheme(MD_THEME_NAME)

    // 关键修复：onMount 时立即 layout 确保首次渲染
    requestAnimationFrame(() => {
      editor.layout()
      editor.focus()
    })
  }, [])

  // 可见时 layout + focus（loading 结束后也需要触发）
  useEffect(() => {
    if (visible && !loading && editorRef.current) {
      const timer = setTimeout(() => {
        editorRef.current?.layout()
        editorRef.current?.focus()
      }, 50)
      return () => clearTimeout(timer)
    }
  }, [visible, loading])

  // ResizeObserver
  useEffect(() => {
    if (!containerRef.current) return
    const ro = new ResizeObserver(() => {
      if (editorRef.current && containerRef.current?.offsetParent) {
        try { editorRef.current.layout() } catch { /* ignore */ }
      }
    })
    ro.observe(containerRef.current)
    return () => ro.disconnect()
  }, [])

  // 拖拽调整分屏比例
  const handleDragStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    const container = splitRef.current
    if (!container) return
    const startX = e.clientX
    const startWidth = container.getBoundingClientRect().width * splitRatio
    document.body.style.userSelect = 'none'
    document.body.style.cursor = 'col-resize'

    const handleMove = (ev: MouseEvent) => {
      if (!container) return
      const totalWidth = container.getBoundingClientRect().width
      const delta = ev.clientX - startX
      const newRatio = Math.max(0.2, Math.min(0.8, (startWidth + delta) / totalWidth))
      setSplitRatio(newRatio)
    }
    const handleUp = () => {
      document.removeEventListener('mousemove', handleMove)
      document.removeEventListener('mouseup', handleUp)
      document.body.style.userSelect = ''
      document.body.style.cursor = ''
      // 拖拽结束后重新 layout
      setTimeout(() => editorRef.current?.layout(), 50)
    }
    document.addEventListener('mousemove', handleMove)
    document.addEventListener('mouseup', handleUp)
  }, [splitRatio])

  const editorLoading = (
    <div className="editor-loading">
      <div className="editor-skeleton">
        <div className="editor-skeleton-line" />
        <div className="editor-skeleton-line short" />
        <div className="editor-skeleton-line" />
        <div className="editor-skeleton-line medium" />
        <div className="editor-skeleton-line" />
      </div>
    </div>
  )

  const showEditor = layoutMode === 'split' || (layoutMode === 'single' && singleView === 'edit')
  const showPreview = layoutMode === 'split' || (layoutMode === 'single' && singleView === 'preview')

  // 始终渲染容器 div，保证 containerRef 和 ResizeObserver 正常工作
  return (
    <div
      className="md-editor-view"
      ref={(el) => {
        (containerRef as React.MutableRefObject<HTMLDivElement | null>).current = el
        ;(splitRef as React.MutableRefObject<HTMLDivElement | null>).current = el
      }}
      style={{ display: visible ? 'flex' : 'none', flex: 1, minHeight: 0 }}
    >
      {loading ? (
        editorLoading
      ) : (
        <>
          {showEditor && (
            <div
              className="md-editor-pane"
              style={{
                width: layoutMode === 'split' ? `${splitRatio * 100}%` : '100%',
                minWidth: 0,
              }}
            >
              <Editor
                language="markdown"
                value={content}
                theme={MD_THEME_NAME}
                loading={editorLoading}
                beforeMount={handleBeforeMount}
                onMount={handleEditorMount}
                onChange={(value) => {
                  if (value !== undefined) onChange(value)
                }}
                options={{
                  fontSize: 13,
                  fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', Menlo, Monaco, monospace",
                  lineHeight: 1.5,
                  wordWrap: 'on',
                  minimap: { enabled: false },
                  scrollBeyondLastLine: false,
                  smoothScrolling: true,
                  cursorBlinking: 'smooth',
                  padding: { top: 8, bottom: 8 },
                  scrollbar: { verticalScrollbarSize: 10, horizontalScrollbarSize: 10 },
                  renderLineHighlight: 'all',
                }}
              />
            </div>
          )}

          {/* 拖拽分隔条 */}
          {layoutMode === 'split' && showEditor && showPreview && (
            <div className="md-editor-split-handle" onMouseDown={handleDragStart} />
          )}

          {showPreview && (
            <div
              className="md-editor-preview"
              style={{
                width: layoutMode === 'split' ? `${(1 - splitRatio) * 100}%` : '100%',
                minWidth: 0,
              }}
            >
              <div className="md-preview-scroll">
                <MarkdownContent text={previewContent} />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}

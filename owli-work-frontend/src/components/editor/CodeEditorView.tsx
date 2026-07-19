/**
 * 代码编辑器视图（Monaco Editor + VSCode Dark 主题）
 *
 * 单个文件编辑器实例，由 CodeEditorPanel 管理多 Tab。
 * 关键设计：
 * - 懒初始化：首次可见时才创建 Monaco 实例
 * - ResizeObserver 监听容器尺寸变化
 * - Ctrl/Cmd+S 快捷键保存
 * - loading 状态显示骨架屏
 */
import { useEffect, useRef, useCallback } from 'react'
import Editor, { type OnMount, type BeforeMount } from '@monaco-editor/react'
import { CODE_THEME, CODE_THEME_NAME } from '@/lib/editorTheme'

interface CodeEditorViewProps {
  path: string
  content: string
  language: string
  visible: boolean
  loading: boolean
  onChange: (content: string) => void
  onSave: () => void
}

export function CodeEditorView({
  path: _path,
  content,
  language,
  visible,
  loading,
  onChange,
  onSave,
}: CodeEditorViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const editorRef = useRef<Parameters<OnMount>[0] | null>(null)
  const onSaveRef = useRef(onSave)
  onSaveRef.current = onSave

  // 主题定义（编辑器创建前）
  const handleBeforeMount: BeforeMount = useCallback((monaco) => {
    try {
      monaco.editor.defineTheme(CODE_THEME_NAME, CODE_THEME)
    } catch {
      // 主题已定义时忽略错误
    }
  }, [])

  // Ctrl/Cmd+S 快捷键
  const handleEditorMount: OnMount = useCallback((editor, monaco) => {
    editorRef.current = editor

    // 注册 Ctrl/Cmd+S 快捷键
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      onSaveRef.current()
    })

    // 确保主题已定义并应用
    try {
      monaco.editor.defineTheme(CODE_THEME_NAME, CODE_THEME)
    } catch {
      // ignore
    }
    monaco.editor.setTheme(CODE_THEME_NAME)

    // 关键修复：onMount 时 Monaco 刚创建实例，需要立即 layout 确保正确渲染
    // 否则首次打开文件时编辑器空白，需要切换 Tab 才能触发 layout
    requestAnimationFrame(() => {
      editor.layout()
      editor.focus()
    })
  }, [])

  // 可见时自动 focus + layout（loading 结束后也需要触发）
  useEffect(() => {
    if (visible && !loading && editorRef.current) {
      const timer = setTimeout(() => {
        editorRef.current?.layout()
        editorRef.current?.focus()
      }, 50)
      return () => clearTimeout(timer)
    }
  }, [visible, loading])

  // ResizeObserver — 容器始终挂载，所以 [] 依赖安全
  useEffect(() => {
    if (!containerRef.current) return
    const ro = new ResizeObserver(() => {
      if (editorRef.current && containerRef.current?.offsetParent) {
        try {
          editorRef.current.layout()
        } catch {
          // ignore
        }
      }
    })
    ro.observe(containerRef.current)
    return () => ro.disconnect()
  }, [])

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

  // 始终渲染容器 div，保证 containerRef 和 ResizeObserver 正常工作
  return (
    <div className="code-editor-view" ref={containerRef} style={{ display: visible ? 'flex' : 'none', flex: 1, minHeight: 0 }}>
      {loading ? (
        editorLoading
      ) : (
        <Editor
          language={language || 'plaintext'}
          value={content}
          theme={CODE_THEME_NAME}
          loading={editorLoading}
          beforeMount={handleBeforeMount}
          onMount={handleEditorMount}
          onChange={(value) => {
            if (value !== undefined) {
              onChange(value)
            }
          }}
          options={{
            fontSize: 13,
            fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', Menlo, Monaco, monospace",
            fontLigatures: true,
            lineHeight: 1.5,
            minimap: { enabled: true, scale: 1 },
            scrollBeyondLastLine: false,
            smoothScrolling: true,
            cursorBlinking: 'smooth',
            cursorSmoothCaretAnimation: 'on',
            tabSize: 2,
            insertSpaces: true,
            wordWrap: 'on',
            automaticLayout: false,
            padding: { top: 8, bottom: 8 },
            scrollbar: {
              verticalScrollbarSize: 10,
              horizontalScrollbarSize: 10,
            },
            renderLineHighlight: 'all',
            bracketPairColorization: { enabled: true },
            guides: { bracketPairs: true, indentation: true },
          }}
        />
      )}
    </div>
  )
}

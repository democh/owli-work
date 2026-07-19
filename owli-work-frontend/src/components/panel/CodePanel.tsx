/**
 * Code 面板（增强 IDE 视图）
 *
 * 集成在右侧面板中，提供完整的 IDE 体验：
 * - 顶部：文件 Tab 栏
 * - 左侧可收起：文件树 EditorSidebar
 * - 中间主区域：代码编辑器 + Git Diff
 * - 底部可收起：终端 TerminalPane
 * - 工具栏：搜索按钮
 */
import { useState, useCallback, useEffect } from 'react'
import { useEditorStore } from '@/stores/editorStore'
import { subscribePanelEvent } from '@/hooks/usePanelBus'
import { CodeEditorView } from '../editor/CodeEditorView'
import { MarkdownEditorView, type EditorLayoutMode, type SingleView } from '../editor/MarkdownEditorView'
import { GitDiffView } from '../editor/GitDiffView'
import { EditorSidebar } from '../editor/EditorSidebar'
import { ScrollableTabs } from '../ui/ScrollableTabs'
import { TerminalPane } from '../terminal/TerminalPane'
import { ChangesPanel } from './ChangesPanel'
import {
  Plus,
  X as XIcon,
  Save,
  FileCode,
  FileText,
  FolderOpen,
  Columns,
  Edit,
  Eye,
  PanelLeft,
  GitBranch,
  Terminal,
  Search,
} from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

export function CodePanel() {
  const codeTabs = useEditorStore((s) => s.codeTabs)
  const mdTabs = useEditorStore((s) => s.mdTabs)
  const activeCodeTabId = useEditorStore((s) => s.activeCodeTabId)
  const activeMdTabId = useEditorStore((s) => s.activeMdTabId)
  const saving = useEditorStore((s) => s.saving)
  const error = useEditorStore((s) => s.error)
  const diffMode = useEditorStore((s) => s.diffMode)
  const allTabs = [...codeTabs, ...mdTabs]
  const hasTabs = allTabs.length > 0
  const activeTab = activeMdTabId
    ? mdTabs.find((t) => t.id === activeMdTabId) || null
    : activeCodeTabId
      ? codeTabs.find((t) => t.id === activeCodeTabId) || null
      : null
  const isActiveMd = activeTab?.editorType === 'md'

  // 默认关闭侧栏、MD 文件默认纯预览模式
  const [showSidebar, setShowSidebar] = useState(false)
  const [layoutMode, setLayoutMode] = useState<EditorLayoutMode>('single')
  const [singleView, setSingleView] = useState<SingleView>('preview')
  const [terminalVisible, setTerminalVisible] = useState(false)
  const [terminalHeight, setTerminalHeight] = useState(220)
  const [createSignal, setCreateSignal] = useState(0)
  const [refreshSignal, setRefreshSignal] = useState(0)

  // 监听文件写入/编辑事件，自动刷新文件树
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const unsub = subscribePanelEvent('*', (event) => {
      // file_written / file_edited 事件携带 meta.op（'write' | 'edit'）
      if ((event.panelType === 'code' || event.panelType === 'md') && event.meta?.op) {
        // 防抖：Agent 连续写入多个文件时合并为一次刷新
        if (timer) clearTimeout(timer)
        timer = setTimeout(() => {
          setRefreshSignal((v) => v + 1)
        }, 300)
      }
    })
    return () => {
      unsub()
      if (timer) clearTimeout(timer)
    }
  }, [])

  const startResize = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    const startY = e.clientY
    const startHeight = terminalHeight
    const onMouseMove = (ev: MouseEvent) => {
      const delta = startY - ev.clientY
      setTerminalHeight(Math.max(100, Math.min(600, startHeight + delta)))
    }
    const onMouseUp = () => {
      document.removeEventListener('mousemove', onMouseMove)
      document.removeEventListener('mouseup', onMouseUp)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
    }
    document.addEventListener('mousemove', onMouseMove)
    document.addEventListener('mouseup', onMouseUp)
    document.body.style.cursor = 'ns-resize'
    document.body.style.userSelect = 'none'
  }, [terminalHeight])

  const handleSymbolSelect = useCallback(
    (_sym: { file_path: string; start_line: number }) => {
      // 符号搜索功能已移除
    },
    [],
  )

  return (
    <div className="code-panel">
      {/* 文件 Tab 栏 + 工具按钮 */}
      <div className="editor-tabs-bar">
        <button
          className="editor-tab-toggle-sidebar"
          onClick={() => setShowSidebar((s) => !s)}
          title={showSidebar ? '隐藏侧栏' : '显示侧栏'}
        >
          <PanelLeft size={14} />
        </button>
        <ScrollableTabs>
          {allTabs.map((tab) => {
            const isActive = tab.id === activeTab?.id
            return (
              <div
                key={tab.id}
                className={`editor-tab ${isActive ? 'active' : ''} ${tab.dirty ? 'dirty' : ''}`}
                onClick={() => useEditorStore.getState().switchTab(tab.id, tab.editorType)}
                title={tab.path}
              >
                {tab.editorType === 'md' ? <FileText size={12} /> : <FileCode size={12} />}
                <span className="editor-tab-label">{tab.filename}</span>
                {tab.dirty && <span className="editor-tab-dirty-dot" />}
                <button
                  className="editor-tab-close"
                  onClick={(e) => {
                    e.stopPropagation()
                    useEditorStore.getState().closeTab(tab.id, tab.editorType)
                  }}
                  title="关闭"
                >
                  <XIcon size={10} />
                </button>
              </div>
            )
          })}
        </ScrollableTabs>
        <div className="code-panel-toolbar-actions">
          <button
            className="editor-tab-new"
            onClick={() => setShowSidebar(true)}
            title="打开侧栏"
          >
            <Search size={14} />
          </button>
          <button
            className={`editor-tab-new${terminalVisible ? ' active' : ''}`}
            onClick={() => setTerminalVisible((v) => !v)}
            title={terminalVisible ? '关闭终端' : '打开终端'}
          >
            <Terminal size={14} />
          </button>
          <button
            className="editor-tab-new"
            onClick={() => {
              if (!showSidebar) setShowSidebar(true)
              setCreateSignal(v => v + 1)
            }}
            title="新建文件"
          >
            <Plus size={14} />
          </button>
        </div>
      </div>

      {/* 主体区域：侧栏 + 编辑器 */}
      <div className="editor-with-sidebar" style={{ flex: 1, overflow: 'hidden' }}>
        {showSidebar && (
          <EditorSidebar
            onOpenFile={(p) => useEditorStore.getState().openFile(p)}
            onClose={() => setShowSidebar(false)}
            filter="all"
            createSignal={createSignal}
            refreshSignal={refreshSignal}
          />
        )}
        <div className="editor-main-content" style={{ display: 'flex', flexDirection: 'column', flex: 1, overflow: 'hidden' }}>
          {/* 编辑器工具栏 */}
          {hasTabs && activeTab && (
            <div className="editor-toolbar">
              <span className="editor-toolbar-path" title={activeTab.path}>
                {activeTab.path}
              </span>
              <div className="editor-toolbar-right">
                {isActiveMd && (
                  <div className="editor-layout-toggle">
                    <button
                      className={`editor-layout-btn ${layoutMode === 'split' ? 'active' : ''}`}
                      onClick={() => setLayoutMode('split')}
                      title="分屏"
                    >
                      <Columns size={14} />
                    </button>
                    <button
                      className={`editor-layout-btn ${layoutMode === 'single' && singleView === 'edit' ? 'active' : ''}`}
                      onClick={() => {
                        setLayoutMode('single')
                        setSingleView('edit')
                      }}
                      title="编辑"
                    >
                      <Edit size={14} />
                    </button>
                    <button
                      className={`editor-layout-btn ${layoutMode === 'single' && singleView === 'preview' ? 'active' : ''}`}
                      onClick={() => {
                        setLayoutMode('single')
                        setSingleView('preview')
                      }}
                      title="预览"
                    >
                      <Eye size={14} />
                    </button>
                  </div>
                )}
                <button
                  className="editor-toolbar-btn"
                  onClick={() => useEditorStore.getState().saveFile(activeTab.id, activeTab.editorType)}
                  disabled={!activeTab.dirty || saving}
                  title="保存"
                >
                  <Save size={14} />
                  <span>{saving ? '保存中...' : '保存'}</span>
                </button>
                <button
                  className={`editor-toolbar-btn${diffMode ? ' active' : ''}`}
                  onClick={() => useEditorStore.getState().toggleDiffMode()}
                  title="Git Diff"
                >
                  <GitBranch size={14} />
                  <span>Diff</span>
                </button>
              </div>
            </div>
          )}

          {/* 编辑器视图区 */}
          <div className="editor-views-container" style={{ flex: 1, overflow: 'hidden' }}>
            {hasTabs ? (
              <>
                {diffMode && activeTab && (
                  <GitDiffView
                    key={`diff-${activeTab.id}`}
                    path={activeTab.path}
                    language={activeTab.language}
                    visible={true}
                  />
                )}
                {!diffMode &&
                  codeTabs.map((tab) => (
                    <CodeEditorView
                      key={tab.id}
                      path={tab.path}
                      content={tab.content}
                      language={tab.language}
                      visible={tab.id === activeTab?.id && !isActiveMd}
                      loading={tab.loading}
                      onChange={(c) => useEditorStore.getState().updateContent(tab.id, 'code', c)}
                      onSave={() => useEditorStore.getState().saveFile(tab.id, 'code')}
                    />
                  ))}
                {!diffMode &&
                  mdTabs.map((tab) => (
                    <MarkdownEditorView
                      key={tab.id}
                      path={tab.path}
                      content={tab.content}
                      visible={tab.id === activeTab?.id && isActiveMd}
                      loading={tab.loading}
                      layoutMode={layoutMode}
                      singleView={singleView}
                      onChange={(c) => useEditorStore.getState().updateContent(tab.id, 'md', c)}
                      onSave={() => useEditorStore.getState().saveFile(tab.id, 'md')}
                    />
                  ))}
              </>
            ) : (
              <div className="editor-empty-state">
                <FileCode size={48} />
                <p>没有打开的文件</p>
                <button className="editor-empty-btn" onClick={() => setShowSidebar(true)}>
                  <FolderOpen size={16} />
                  <span>打开文件夹</span>
                </button>
              </div>
            )}
          </div>

          {/* 底部终端 */}
          {terminalVisible && (
            <div className="code-panel-terminal" style={{ height: terminalHeight }}>
              <div className="terminal-resize-handle" onMouseDown={startResize} />
              <TerminalPane onClose={() => setTerminalVisible(false)} />
            </div>
          )}

          {/* Changes 汇总面板（底部，可折叠） */}
          <ChangesPanel />
        </div>
      </div>

      {/* 错误提示 */}
      {error && hasTabs && (
        <div className="editor-panel-error">
          <span>{error}</span>
          <button
            onClick={() => useEditorStore.getState().clearError()}
            className="editor-error-dismiss"
            title="关闭"
          >
            <XIcon size={12} />
          </button>
        </div>
      )}

      {/* 底部代码状态栏 */}
      <CodeStatusBar activeTabLanguage={activeTab?.language || null} />
    </div>
  )
}

/**
 * Code 面板底部状态栏
 *
 * 显示代码相关信息：
 * - 当前文件语言标签
 */
function CodeStatusBar({ activeTabLanguage }: { activeTabLanguage: string | null }) {
  return (
    <div className="code-status-bar">
      <div className="status-bar-spacer" />

      {/* 当前文件语言 */}
      {activeTabLanguage && (
        <div className="status-bar-section">
          <span className="status-bar-tag">{activeTabLanguage}</span>
        </div>
      )}
    </div>
  )
}

/**
 * 统一编辑器面板（合并 Code + MD）
 */
import { useState } from 'react'
import { useEditorStore } from '@/stores/editorStore'
import { CodeEditorView } from '../editor/CodeEditorView'
import { MarkdownEditorView, type EditorLayoutMode, type SingleView } from '../editor/MarkdownEditorView'
import { GitDiffView } from '../editor/GitDiffView'
import { FileBrowser } from '../editor/FileBrowser'
import { EditorSidebar } from '../editor/EditorSidebar'
import { ScrollableTabs } from '../ui/ScrollableTabs'
import { Plus, X as XIcon, Save, FileCode, FileText, FolderOpen, Columns, Edit, Eye, PanelLeft, GitBranch } from 'lucide-react'

export function UnifiedEditorPanel() {
  const codeTabs = useEditorStore((s) => s.codeTabs)
  const mdTabs = useEditorStore((s) => s.mdTabs)
  const activeCodeTabId = useEditorStore((s) => s.activeCodeTabId)
  const activeMdTabId = useEditorStore((s) => s.activeMdTabId)
  const fileBrowserOpen = useEditorStore((s) => s.fileBrowserOpen)
  const saving = useEditorStore((s) => s.saving)
  const error = useEditorStore((s) => s.error)
  const diffMode = useEditorStore((s) => s.diffMode)
  const allTabs = [...codeTabs, ...mdTabs]
  const hasTabs = allTabs.length > 0
  const activeTab = activeMdTabId ? mdTabs.find(t => t.id === activeMdTabId) || null : activeCodeTabId ? codeTabs.find(t => t.id === activeCodeTabId) || null : null
  const isActiveMd = activeTab?.editorType === 'md'
  const [showSidebar, setShowSidebar] = useState(true)
  const [layoutMode, setLayoutMode] = useState<EditorLayoutMode>('split')
  const [singleView, setSingleView] = useState<SingleView>('edit')

  return (
    <div className="editor-panel unified-editor-panel">
      <div className="editor-tabs-bar">
        <button className="editor-tab-toggle-sidebar" onClick={() => setShowSidebar(s => !s)} title={showSidebar ? '隐藏侧栏' : '显示侧栏'}><PanelLeft size={14} /></button>
        <ScrollableTabs>
          {allTabs.map((tab) => {
            const isActive = tab.id === activeTab?.id
            return (
              <div key={tab.id} className={`editor-tab ${isActive ? 'active' : ''} ${tab.dirty ? 'dirty' : ''}`}
                onClick={() => useEditorStore.getState().switchTab(tab.id, tab.editorType)} title={tab.path}>
                {tab.editorType === 'md' ? <FileText size={12} /> : <FileCode size={12} />}
                <span className="editor-tab-label">{tab.filename}</span>
                {tab.dirty && <span className="editor-tab-dirty-dot" />}
                <button className="editor-tab-close" onClick={(e) => { e.stopPropagation(); useEditorStore.getState().closeTab(tab.id, tab.editorType) }} title="关闭"><XIcon size={10} /></button>
              </div>
            )
          })}
        </ScrollableTabs>
        <button className="editor-tab-new" onClick={() => setShowSidebar(s => !s)} title="打开文件夹"><Plus size={14} /></button>
      </div>
      <div className="editor-with-sidebar">
        {showSidebar && <EditorSidebar onOpenFile={(p) => useEditorStore.getState().openFile(p)} onClose={() => setShowSidebar(false)} filter="all" />}
        <div className="editor-main-content">
          {hasTabs && activeTab && (
            <div className="editor-toolbar">
              <span className="editor-toolbar-path" title={activeTab.path}>{activeTab.path}</span>
              <div className="editor-toolbar-right">
                {isActiveMd && (
                  <div className="editor-layout-toggle">
                    <button className={`editor-layout-btn ${layoutMode === 'split' ? 'active' : ''}`} onClick={() => setLayoutMode('split')} title="分屏"><Columns size={14} /></button>
                    <button className={`editor-layout-btn ${layoutMode === 'single' && singleView === 'edit' ? 'active' : ''}`} onClick={() => { setLayoutMode('single'); setSingleView('edit') }} title="编辑"><Edit size={14} /></button>
                    <button className={`editor-layout-btn ${layoutMode === 'single' && singleView === 'preview' ? 'active' : ''}`} onClick={() => { setLayoutMode('single'); setSingleView('preview') }} title="预览"><Eye size={14} /></button>
                  </div>
                )}
                <button className="editor-toolbar-btn" onClick={() => useEditorStore.getState().saveFile(activeTab.id, activeTab.editorType)} disabled={!activeTab.dirty || saving} title="保存"><Save size={14} /><span>{saving ? '保存中...' : '保存'}</span></button>
                <button className={`editor-toolbar-btn${diffMode ? ' active' : ''}`} onClick={() => useEditorStore.getState().toggleDiffMode()} title="Git Diff"><GitBranch size={14} /><span>Diff</span></button>
              </div>
            </div>
          )}
          {hasTabs && (
            <div className="editor-views-container">
              {/* Git Diff 视图 */}
              {diffMode && activeTab && (
                <GitDiffView
                  key={`diff-${activeTab.id}`}
                  path={activeTab.path}
                  language={activeTab.language}
                  visible={true}
                />
              )}
              {/* 正常编辑视图（diff 模式下隐藏） */}
              {!diffMode && codeTabs.map((tab) => (
                <CodeEditorView key={tab.id} path={tab.path} content={tab.content} language={tab.language} visible={tab.id === activeTab?.id && !isActiveMd} loading={tab.loading}
                  onChange={(c) => useEditorStore.getState().updateContent(tab.id, 'code', c)} onSave={() => useEditorStore.getState().saveFile(tab.id, 'code')} />
              ))}
              {!diffMode && mdTabs.map((tab) => (
                <MarkdownEditorView key={tab.id} path={tab.path} content={tab.content} visible={tab.id === activeTab?.id && isActiveMd} loading={tab.loading} layoutMode={layoutMode} singleView={singleView}
                  onChange={(c) => useEditorStore.getState().updateContent(tab.id, 'md', c)} onSave={() => useEditorStore.getState().saveFile(tab.id, 'md')} />
              ))}
            </div>
          )}
          {!hasTabs && (
            <div className="editor-empty-state">
              <FileCode size={48} /><p>没有打开的文件</p>
              <button className="editor-empty-btn" onClick={() => setShowSidebar(true)}><FolderOpen size={16} /><span>打开文件夹</span></button>
            </div>
          )}
        </div>
      </div>
      {fileBrowserOpen && <FileBrowser onOpen={(p) => useEditorStore.getState().openFile(p)} onClose={() => useEditorStore.getState().closeFileBrowser()} filter="all" />}
      {error && hasTabs && <div className="editor-panel-error"><span>{error}</span><button onClick={() => useEditorStore.getState().clearError()} className="editor-error-dismiss" title="关闭"><XIcon size={12} /></button></div>}
    </div>
  )
}

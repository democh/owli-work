/**
 * Markdown 编辑器面板（已被 UnifiedEditorPanel 替代，保留兼容）
 */
import { useState } from 'react'
import { useEditorStore } from '@/stores/editorStore'
import { MarkdownEditorView, type EditorLayoutMode, type SingleView } from '../editor/MarkdownEditorView'
import { FileBrowser } from '../editor/FileBrowser'
import { EditorSidebar } from '../editor/EditorSidebar'
import { Plus, X as XIcon, Save, FileText, FolderOpen, Columns, Edit, Eye, PanelLeft } from 'lucide-react'

export function MarkdownEditorPanel() {
  const mdTabs = useEditorStore((s) => s.mdTabs)
  const activeMdTabId = useEditorStore((s) => s.activeMdTabId)
  const fileBrowserOpen = useEditorStore((s) => s.fileBrowserOpen)
  const fileBrowserTarget = useEditorStore((s) => s.fileBrowserTarget)
  const saving = useEditorStore((s) => s.saving)
  const error = useEditorStore((s) => s.error)
  const hasTabs = mdTabs.length > 0
  const activeMdTab = mdTabs.find(t => t.id === activeMdTabId) || null
  const [layoutMode, setLayoutMode] = useState<EditorLayoutMode>('split')
  const [singleView, setSingleView] = useState<SingleView>('edit')
  const [showSidebar, setShowSidebar] = useState(false)

  return (
    <div className="editor-panel md-editor-panel">
      <div className="editor-tabs-bar">
        <button className="editor-tab-toggle-sidebar" onClick={() => setShowSidebar(s => !s)}><PanelLeft size={14} /></button>
        <div className="editor-tabs-list">
          {mdTabs.map((tab) => (
            <div key={tab.id} className={`editor-tab ${tab.id === activeMdTabId ? 'active' : ''} ${tab.dirty ? 'dirty' : ''}`}
              onClick={() => useEditorStore.getState().switchTab(tab.id, 'md')} title={tab.path}>
              <FileText size={12} /><span className="editor-tab-label">{tab.filename}</span>
              {tab.dirty && <span className="editor-tab-dirty-dot" />}
              <button className="editor-tab-close" onClick={(e) => { e.stopPropagation(); useEditorStore.getState().closeTab(tab.id, 'md') }}><XIcon size={10} /></button>
            </div>
          ))}
        </div>
        <button className="editor-tab-new" onClick={() => useEditorStore.getState().openFileBrowser('md')}><Plus size={14} /></button>
      </div>
      <div className="editor-with-sidebar">
        {showSidebar && <EditorSidebar onOpenFile={(p) => useEditorStore.getState().openFile(p, 'md')} onClose={() => setShowSidebar(false)} filter="md" />}
        <div className="editor-main-content">
          {hasTabs && activeMdTab && (
            <div className="editor-toolbar">
              <span className="editor-toolbar-path">{activeMdTab.path}</span>
              <div className="editor-toolbar-right">
                <div className="editor-layout-toggle">
                  <button className={`editor-layout-btn ${layoutMode === 'split' ? 'active' : ''}`} onClick={() => setLayoutMode('split')}><Columns size={14} /></button>
                  <button className={`editor-layout-btn ${layoutMode === 'single' && singleView === 'edit' ? 'active' : ''}`} onClick={() => { setLayoutMode('single'); setSingleView('edit') }}><Edit size={14} /></button>
                  <button className={`editor-layout-btn ${layoutMode === 'single' && singleView === 'preview' ? 'active' : ''}`} onClick={() => { setLayoutMode('single'); setSingleView('preview') }}><Eye size={14} /></button>
                </div>
                <button className="editor-toolbar-btn" onClick={() => useEditorStore.getState().saveFile(activeMdTab.id, 'md')} disabled={!activeMdTab.dirty || saving}><Save size={14} /><span>{saving ? '保存中...' : '保存'}</span></button>
              </div>
            </div>
          )}
          {mdTabs.map((tab) => (
            <MarkdownEditorView key={tab.id} path={tab.path} content={tab.content} visible={tab.id === activeMdTabId} loading={tab.loading} layoutMode={layoutMode} singleView={singleView}
              onChange={(c) => useEditorStore.getState().updateContent(tab.id, 'md', c)} onSave={() => useEditorStore.getState().saveFile(tab.id, 'md')} />
          ))}
          {!hasTabs && <div className="editor-empty-state"><FileText size={48} /><p>没有打开的 Markdown 文件</p><button className="editor-empty-btn" onClick={() => useEditorStore.getState().openFileBrowser('md')}><FolderOpen size={16} /><span>打开文件</span></button></div>}
        </div>
      </div>
      {fileBrowserOpen && (fileBrowserTarget === 'md' || fileBrowserTarget === 'auto') && <FileBrowser onOpen={(p) => useEditorStore.getState().openFile(p, 'md')} onClose={() => useEditorStore.getState().closeFileBrowser()} filter="md" />}
      {error && hasTabs && <div className="editor-panel-error"><span>{error}</span><button onClick={() => useEditorStore.getState().clearError()} className="editor-error-dismiss"><XIcon size={12} /></button></div>}
    </div>
  )
}

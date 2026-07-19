/**
 * 代码编辑器面板（已被 UnifiedEditorPanel 替代，保留兼容）
 */
import { useState } from 'react'
import { useEditorStore } from '@/stores/editorStore'
import { CodeEditorView } from '../editor/CodeEditorView'
import { FileBrowser } from '../editor/FileBrowser'
import { EditorSidebar } from '../editor/EditorSidebar'
import { Plus, X as XIcon, Save, FileCode, FolderOpen, PanelLeft } from 'lucide-react'

export function CodeEditorPanel() {
  const codeTabs = useEditorStore((s) => s.codeTabs)
  const activeCodeTabId = useEditorStore((s) => s.activeCodeTabId)
  const fileBrowserOpen = useEditorStore((s) => s.fileBrowserOpen)
  const fileBrowserTarget = useEditorStore((s) => s.fileBrowserTarget)
  const saving = useEditorStore((s) => s.saving)
  const error = useEditorStore((s) => s.error)
  const hasTabs = codeTabs.length > 0
  const activeCodeTab = codeTabs.find(t => t.id === activeCodeTabId) || null
  const [showSidebar, setShowSidebar] = useState(false)

  return (
    <div className="editor-panel code-editor-panel">
      <div className="editor-tabs-bar">
        <button className="editor-tab-toggle-sidebar" onClick={() => setShowSidebar(s => !s)}><PanelLeft size={14} /></button>
        <div className="editor-tabs-list">
          {codeTabs.map((tab) => (
            <div key={tab.id} className={`editor-tab ${tab.id === activeCodeTabId ? 'active' : ''} ${tab.dirty ? 'dirty' : ''}`}
              onClick={() => useEditorStore.getState().switchTab(tab.id, 'code')} title={tab.path}>
              <FileCode size={12} /><span className="editor-tab-label">{tab.filename}</span>
              {tab.dirty && <span className="editor-tab-dirty-dot" />}
              <button className="editor-tab-close" onClick={(e) => { e.stopPropagation(); useEditorStore.getState().closeTab(tab.id, 'code') }}><XIcon size={10} /></button>
            </div>
          ))}
        </div>
        <button className="editor-tab-new" onClick={() => useEditorStore.getState().openFileBrowser('code')}><Plus size={14} /></button>
      </div>
      <div className="editor-with-sidebar">
        {showSidebar && <EditorSidebar onOpenFile={(p) => useEditorStore.getState().openFile(p, 'code')} onClose={() => setShowSidebar(false)} filter="code" />}
        <div className="editor-main-content">
          {hasTabs && activeCodeTab && (
            <div className="editor-toolbar">
              <span className="editor-toolbar-path">{activeCodeTab.path}</span>
              <button className="editor-toolbar-btn" onClick={() => useEditorStore.getState().saveFile(activeCodeTab.id, 'code')} disabled={!activeCodeTab.dirty || saving}><Save size={14} /><span>{saving ? '保存中...' : '保存'}</span></button>
            </div>
          )}
          {codeTabs.map((tab) => (
            <CodeEditorView key={tab.id} path={tab.path} content={tab.content} language={tab.language} visible={tab.id === activeCodeTabId} loading={tab.loading}
              onChange={(c) => useEditorStore.getState().updateContent(tab.id, 'code', c)} onSave={() => useEditorStore.getState().saveFile(tab.id, 'code')} />
          ))}
          {!hasTabs && <div className="editor-empty-state"><FileCode size={48} /><p>没有打开的文件</p><button className="editor-empty-btn" onClick={() => useEditorStore.getState().openFileBrowser('code')}><FolderOpen size={16} /><span>打开文件</span></button></div>}
        </div>
      </div>
      {fileBrowserOpen && (fileBrowserTarget === 'code' || fileBrowserTarget === 'auto') && <FileBrowser onOpen={(p) => useEditorStore.getState().openFile(p, 'code')} onClose={() => useEditorStore.getState().closeFileBrowser()} filter="all" />}
      {error && hasTabs && <div className="editor-panel-error"><span>{error}</span><button onClick={() => useEditorStore.getState().clearError()} className="editor-error-dismiss"><XIcon size={12} /></button></div>}
    </div>
  )
}

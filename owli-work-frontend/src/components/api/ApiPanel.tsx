/**
 * API 测试面板入口
 *
 * 布局：顶栏（项目操作 + 环境 + 导入）+ 左侧集合树 + 右侧请求构建器/编排执行
 */
import { useEffect, useState } from 'react'
import { Upload, Trash2, FolderPlus } from 'lucide-react'
import { useApiStore } from '@/stores/apiStore'
import { CollectionSidebar } from './CollectionSidebar'
import { RequestBuilder } from './RequestBuilder'
import { SequenceRunner } from './SequenceRunner'
import { ImportDialog } from './ImportDialog'
import { EnvironmentSelector } from './EnvironmentSelector'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'

export function ApiPanel() {
  const loadProjects = useApiStore((s) => s.loadProjects)
  const activeProjectId = useApiStore((s) => s.activeProjectId)
  const createProject = useApiStore((s) => s.createProject)
  const deleteProject = useApiStore((s) => s.deleteProject)
  const setShowImportDialog = useApiStore((s) => s.setShowImportDialog)
  const viewMode = useApiStore((s) => s.viewMode)
  const error = useApiStore((s) => s.error)
  const clearError = useApiStore((s) => s.clearError)

  const [showNewProject, setShowNewProject] = useState(false)
  const [newProjectName, setNewProjectName] = useState('')
  const [newProjectBaseUrl, setNewProjectBaseUrl] = useState('')
  const [sidebarWidth, setSidebarWidth] = useState(200)
  const [dragging, setDragging] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  useEffect(() => {
    loadProjects()
  }, [loadProjects])

  const handleCreateProject = () => {
    if (!newProjectName.trim()) return
    createProject(newProjectName.trim(), newProjectBaseUrl.trim())
    setNewProjectName('')
    setNewProjectBaseUrl('')
    setShowNewProject(false)
  }

  const handleDeleteProject = () => {
    if (!activeProjectId) return
    setShowDeleteConfirm(true)
  }

  const confirmDeleteProject = () => {
    if (activeProjectId) deleteProject(activeProjectId)
    setShowDeleteConfirm(false)
  }

  const handleDragStart = (e: React.MouseEvent) => {
    e.preventDefault()
    setDragging(true)
    const startX = e.clientX
    const startWidth = sidebarWidth

    const handleMove = (ev: MouseEvent) => {
      const delta = ev.clientX - startX
      const newWidth = Math.max(140, Math.min(400, startWidth + delta))
      setSidebarWidth(newWidth)
    }

    const handleUp = () => {
      setDragging(false)
      document.removeEventListener('mousemove', handleMove)
      document.removeEventListener('mouseup', handleUp)
    }

    document.addEventListener('mousemove', handleMove)
    document.addEventListener('mouseup', handleUp)
  }

  return (
    <div className="api-panel">
      {/* 顶栏 */}
      <div className="api-panel-toolbar">
        <div className="api-panel-toolbar-left">
          {showNewProject ? (
            <div className="api-new-project-form">
              <input
                className="api-input"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                placeholder="项目名称"
                onKeyDown={(e) => { if (e.key === 'Enter') handleCreateProject() }}
                autoFocus
              />
              <input
                className="api-input api-input-url"
                value={newProjectBaseUrl}
                onChange={(e) => setNewProjectBaseUrl(e.target.value)}
                placeholder="Base URL (可选)"
                onKeyDown={(e) => { if (e.key === 'Enter') handleCreateProject() }}
              />
              <button className="api-btn-primary" onClick={handleCreateProject} disabled={!newProjectName.trim()}>
                创建
              </button>
              <button className="api-btn-text" onClick={() => setShowNewProject(false)}>取消</button>
            </div>
          ) : (
            <>
              <button
                className="api-btn-icon"
                onClick={() => setShowNewProject(true)}
                title="新建项目"
              >
                <FolderPlus size={14} />
              </button>
              <button
                className="api-btn-icon"
                onClick={() => setShowImportDialog(true)}
                title="导入 OpenAPI"
                disabled={!activeProjectId}
              >
                <Upload size={14} />
              </button>
              {activeProjectId && (
                <button
                  className="api-btn-icon api-btn-danger"
                  onClick={handleDeleteProject}
                  title="删除项目"
                >
                  <Trash2 size={14} />
                </button>
              )}
            </>
          )}
        </div>

        <div className="api-panel-toolbar-right">
          <EnvironmentSelector />
        </div>
      </div>

      {/* 错误提示 */}
      {error && (
        <div className="api-panel-error">
          <span>{error}</span>
          <button onClick={clearError}>×</button>
        </div>
      )}

      {/* 主体 */}
      <div className="api-panel-body">
        {/* 左侧集合树 */}
        <div className="api-panel-sidebar" style={{ width: sidebarWidth, flexShrink: 0 }}>
          <CollectionSidebar />
        </div>

        {/* 拖拽分隔条 */}
        <div
          className={`api-panel-resizer ${dragging ? 'dragging' : ''}`}
          onMouseDown={handleDragStart}
        />

        {/* 右侧内容区 */}
        <div className="api-panel-main">
          {viewMode === 'request' ? <RequestBuilder /> : <SequenceRunner />}
        </div>
      </div>

      {/* 导入对话框 */}
      <ImportDialog />

      {/* 删除确认 */}
      <ConfirmDialog
        open={showDeleteConfirm}
        message="确定删除当前项目？所有请求和编排将被删除，此操作不可恢复。"
        onConfirm={confirmDeleteProject}
        onCancel={() => setShowDeleteConfirm(false)}
      />
    </div>
  )
}

/**
 * 集合侧边栏：项目选择 + 请求列表 + 编排列表
 *
 * 左侧窄列，展示当前项目的请求树和编排列表。
 */
import { useState } from 'react'
import { Plus, Trash2, Folder, Play, Send, ListOrdered, ChevronDown, ChevronRight } from 'lucide-react'
import { useApiStore, METHOD_COLORS } from '@/stores/apiStore'
import type { ApiRequest } from '@/stores/apiStore'

export function CollectionSidebar() {
  const projects = useApiStore((s) => s.projects)
  const activeProject = useApiStore((s) => s.activeProject)
  const activeProjectId = useApiStore((s) => s.activeProjectId)
  const selectedRequestId = useApiStore((s) => s.selectedRequestId)
  const activeSequenceId = useApiStore((s) => s.activeSequenceId)
  const viewMode = useApiStore((s) => s.viewMode)

  const selectProject = useApiStore((s) => s.selectProject)
  const selectRequest = useApiStore((s) => s.selectRequest)
  const addNewRequest = useApiStore((s) => s.addNewRequest)
  const deleteRequest = useApiStore((s) => s.deleteRequest)
  const selectSequence = useApiStore((s) => s.selectSequence)
  const addNewSequence = useApiStore((s) => s.addNewSequence)
  const deleteSequence = useApiStore((s) => s.deleteSequence)

  const [showRequests, setShowRequests] = useState(true)
  const [showSequences, setShowSequences] = useState(true)
  const [showProjectMenu, setShowProjectMenu] = useState(false)

  const handleSelectProject = (id: string) => {
    selectProject(id)
    setShowProjectMenu(false)
  }

  return (
    <div className="api-collection-sidebar">
      {/* 项目选择器 */}
      <div className="api-project-selector">
        <button
          className="api-project-current"
          onClick={() => setShowProjectMenu(!showProjectMenu)}
        >
          <Folder size={13} />
          <span className="api-project-name">{activeProject?.name || '选择项目'}</span>
          <ChevronDown size={12} />
        </button>
        {showProjectMenu && (
          <div className="api-project-menu">
            {projects.length === 0 && (
              <div className="api-project-menu-empty">暂无项目，请创建</div>
            )}
            {projects.map((p) => (
              <button
                key={p.id}
                className={`api-project-menu-item ${p.id === activeProjectId ? 'active' : ''}`}
                onClick={() => handleSelectProject(p.id)}
              >
                <span>{p.name}</span>
                <span className="api-project-menu-count">{p.request_count}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {activeProject && (
        <>
          {/* 请求列表 */}
          <div className="api-sidebar-section">
            <div
              className="api-sidebar-section-header"
              onClick={() => setShowRequests(!showRequests)}
            >
              {showRequests ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              <span>请求</span>
              <span className="api-sidebar-count">{activeProject.requests.length}</span>
              <button
                className="api-sidebar-add"
                onClick={(e) => { e.stopPropagation(); addNewRequest() }}
                title="添加请求"
              >
                <Plus size={12} />
              </button>
            </div>
            {showRequests && (
              <div className="api-sidebar-list">
                {activeProject.requests.length === 0 && (
                  <div className="api-sidebar-empty">点击 + 添加请求</div>
                )}
                {activeProject.requests.map((req) => (
                  <RequestItem
                    key={req.id}
                    req={req}
                    selected={req.id === selectedRequestId && viewMode === 'request'}
                    onSelect={() => selectRequest(req.id)}
                    onDelete={() => deleteRequest(req.id)}
                  />
                ))}
              </div>
            )}
          </div>

          {/* 编排列表 */}
          <div className="api-sidebar-section">
            <div
              className="api-sidebar-section-header"
              onClick={() => setShowSequences(!showSequences)}
            >
              {showSequences ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              <ListOrdered size={12} />
              <span>编排</span>
              <span className="api-sidebar-count">{activeProject.sequences.length}</span>
              <button
                className="api-sidebar-add"
                onClick={(e) => { e.stopPropagation(); addNewSequence() }}
                title="添加编排"
              >
                <Plus size={12} />
              </button>
            </div>
            {showSequences && (
              <div className="api-sidebar-list">
                {activeProject.sequences.length === 0 && (
                  <div className="api-sidebar-empty">点击 + 添加编排</div>
                )}
                {activeProject.sequences.map((seq) => (
                  <div
                    key={seq.id}
                    className={`api-sidebar-item ${seq.id === activeSequenceId && viewMode === 'sequence' ? 'selected' : ''}`}
                    onClick={() => selectSequence(seq.id)}
                  >
                    <Play size={11} />
                    <span className="api-sidebar-item-name">{seq.name}</span>
                    <span className="api-sidebar-item-count">{seq.steps?.length || 0}步</span>
                    <button
                      className="api-sidebar-item-del"
                      onClick={(e) => { e.stopPropagation(); deleteSequence(seq.id) }}
                    >
                      <Trash2 size={10} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {!activeProject && (
        <div className="api-sidebar-no-project">
          <Send size={24} />
          <p>选择或创建一个项目开始</p>
        </div>
      )}
    </div>
  )
}

function RequestItem({
  req,
  selected,
  onSelect,
  onDelete,
}: {
  req: ApiRequest
  selected: boolean
  onSelect: () => void
  onDelete: () => void
}) {
  return (
    <div
      className={`api-sidebar-item ${selected ? 'selected' : ''}`}
      onClick={onSelect}
    >
      <span
        className="api-method-badge"
        style={{ color: METHOD_COLORS[req.method] || '#6b7280' }}
      >
        {req.method}
      </span>
      <span className="api-sidebar-item-name">{req.name}</span>
      <button
        className="api-sidebar-item-del"
        onClick={(e) => { e.stopPropagation(); onDelete() }}
      >
        <Trash2 size={10} />
      </button>
    </div>
  )
}

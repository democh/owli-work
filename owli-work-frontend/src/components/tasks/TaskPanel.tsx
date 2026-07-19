/**
 * 多任务面板
 *
 * 管理并行 Agent 任务：
 * - 创建任务（独立分支 + Worktree）
 * - 查看任务列表和状态
 * - 查看 diff、合并、取消任务
 */
import { useEffect, useState, useCallback } from 'react'
import { Plus, GitBranch, Loader2, Check, X, GitMerge, Eye, RefreshCw, Clock } from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

interface Task {
  id: string
  prompt: string
  branch: string
  worktree_path: string
  status: string
  created_at: number
  updated_at: number
  result: string
  error: string
}

interface TaskDiff {
  task_id: string
  branch: string
  diff: string
  changed_files: string[]
}

const STATUS_ICONS: Record<string, typeof Loader2> = {
  pending: Clock,
  running: Loader2,
  completed: Check,
  failed: X,
  cancelled: X,
  merged: GitMerge,
}

const STATUS_COLORS: Record<string, string> = {
  pending: '#8c8c8c',
  running: '#e2a03f',
  completed: '#28c76f',
  failed: '#ea5455',
  cancelled: '#8c8c8c',
  merged: '#7367f0',
}

export function TaskPanel() {
  const [tasks, setTasks] = useState<Task[]>([])
  const [loading, setLoading] = useState(true)
  const [showCreate, setShowCreate] = useState(false)
  const [newPrompt, setNewPrompt] = useState('')
  const [newBranch, setNewBranch] = useState('')
  const [selectedTask, setSelectedTask] = useState<string | null>(null)
  const [diff, setDiff] = useState<TaskDiff | null>(null)

  const fetchTasks = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/tasks`)
      if (res.ok) {
        const data = await res.json()
        setTasks(data.tasks || [])
      }
    } catch { /* ignore */ }
    setLoading(false)
  }, [])

  useEffect(() => {
    fetchTasks()
    const interval = setInterval(fetchTasks, 5000)
    return () => clearInterval(interval)
  }, [fetchTasks])

  const createTask = useCallback(async () => {
    if (!newPrompt.trim()) return
    try {
      await fetch(`${API_BASE}/api/tasks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: newPrompt, branch_name: newBranch || undefined }),
      })
      setNewPrompt('')
      setNewBranch('')
      setShowCreate(false)
      fetchTasks()
    } catch { /* ignore */ }
  }, [newPrompt, newBranch, fetchTasks])

  const viewDiff = useCallback(async (taskId: string) => {
    try {
      const res = await fetch(`${API_BASE}/api/tasks/${taskId}/diff`)
      if (res.ok) {
        const data = await res.json()
        setDiff(data)
        setSelectedTask(taskId)
      }
    } catch { /* ignore */ }
  }, [])

  const mergeTask = useCallback(async (taskId: string) => {
    try {
      await fetch(`${API_BASE}/api/tasks/${taskId}/merge`, { method: 'POST' })
      fetchTasks()
      setDiff(null)
      setSelectedTask(null)
    } catch { /* ignore */ }
  }, [fetchTasks])

  const cancelTask = useCallback(async (taskId: string) => {
    try {
      await fetch(`${API_BASE}/api/tasks/${taskId}/cancel`, { method: 'POST' })
      fetchTasks()
    } catch { /* ignore */ }
  }, [fetchTasks])

  return (
    <div className="task-panel">
      <div className="task-panel-header">
        <h3>并行任务</h3>
        <div className="task-panel-actions">
          <button className="task-refresh-btn" onClick={fetchTasks} title="刷新">
            <RefreshCw size={14} />
          </button>
          <button className="task-new-btn" onClick={() => setShowCreate(!showCreate)} title="新建任务">
            <Plus size={14} />
          </button>
        </div>
      </div>

      {showCreate && (
        <div className="task-create-form">
          <input
            type="text"
            placeholder="任务描述..."
            value={newPrompt}
            onChange={(e) => setNewPrompt(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && createTask()}
          />
          <input
            type="text"
            placeholder="分支名（可选）"
            value={newBranch}
            onChange={(e) => setNewBranch(e.target.value)}
          />
          <button onClick={createTask} disabled={!newPrompt.trim()}>创建</button>
        </div>
      )}

      <div className="task-list">
        {loading ? (
          <div className="task-empty">加载中...</div>
        ) : tasks.length === 0 ? (
          <div className="task-empty">暂无并行任务</div>
        ) : (
          tasks.map((task) => {
            const Icon = STATUS_ICONS[task.status] || Clock
            const color = STATUS_COLORS[task.status] || '#8c8c8c'
            return (
              <div key={task.id} className={`task-item ${selectedTask === task.id ? 'selected' : ''}`}>
                <div className="task-item-header">
                  <Icon size={12} color={color} className={task.status === 'running' ? 'spin' : ''} />
                  <span className="task-item-prompt">{task.prompt}</span>
                </div>
                <div className="task-item-meta">
                  <GitBranch size={10} />
                  <span>{task.branch}</span>
                  <span className="task-item-status" style={{ color }}>{task.status}</span>
                </div>
                {task.error && <div className="task-item-error">{task.error}</div>}
                <div className="task-item-actions">
                  <button onClick={() => viewDiff(task.id)} title="查看 diff">
                    <Eye size={12} />
                  </button>
                  {task.status === 'completed' && (
                    <button onClick={() => mergeTask(task.id)} title="合并">
                      <GitMerge size={12} />
                    </button>
                  )}
                  {(task.status === 'running' || task.status === 'pending') && (
                    <button onClick={() => cancelTask(task.id)} title="取消">
                      <X size={12} />
                    </button>
                  )}
                </div>
              </div>
            )
          })
        )}
      </div>

      {diff && (
        <div className="task-diff-viewer">
          <div className="task-diff-header">
            <span>Diff: {diff.branch}</span>
            <button onClick={() => { setDiff(null); setSelectedTask(null) }}>
              <X size={14} />
            </button>
          </div>
          {diff.changed_files.length > 0 && (
            <div className="task-diff-files">
              {diff.changed_files.map((f, i) => (
                <div key={i} className="task-diff-file">{f}</div>
              ))}
            </div>
          )}
          {diff.diff && (
            <pre className="task-diff-content">{diff.diff}</pre>
          )}
          {!diff.diff && <div className="task-empty">无变更</div>}
        </div>
      )}
    </div>
  )
}

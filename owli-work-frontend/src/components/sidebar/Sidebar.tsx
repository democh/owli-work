import { useState, useEffect } from 'react'
import { X, Pencil, MessageSquare } from 'lucide-react'
import type { SessionSummary } from '@/lib/types'
import { useAgentStore } from '@/stores/agentStore'
import { useUIStore } from '@/stores/uiStore'
import { refreshMemory, createSession, switchSession, deleteSession, renameSession } from '@/stores/wsConnection'

type TabType = 'sessions' | 'memory'

export function Sidebar() {
  const open = useUIStore((s) => s.sidebarOpen)
  const toggleSidebar = useUIStore((s) => s.toggleSidebar)
  const memoryResult = useAgentStore((s) => s.memoryResult)
  const sessions = useAgentStore((s) => s.sessions)
  const activeSessionId = useAgentStore((s) => s.activeSessionId)
  const [tab, setTab] = useState<TabType>('sessions')

  // 首次挂载时自动加载会话和记忆列表
  useEffect(() => {
    refreshMemory()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const switchTab = (t: TabType) => {
    setTab(t)
    if (t === 'memory') refreshMemory()
  }

  const tabTitle = tab === 'sessions' ? '会话' : '记忆'

  return (
    <div className={`sidebar${open ? '' : ' collapsed'}`}>
      <div className="sidebar-header">
        <span className="sidebar-title">{tabTitle}</span>
        <button className="sidebar-close-btn" onClick={toggleSidebar} title="关闭侧边栏">
          <X size={14} />
        </button>
      </div>
      <div className="sidebar-tabs sidebar-tabs-2">
        <div className={`sidebar-tab${tab === 'sessions' ? ' active' : ''}`} onClick={() => switchTab('sessions')}>会话</div>
        <div className={`sidebar-tab${tab === 'memory' ? ' active' : ''}`} onClick={() => switchTab('memory')}>记忆</div>
      </div>
      <div className="sidebar-content">
        {tab === 'sessions' ? (
          <SessionList
            sessions={sessions}
            activeSessionId={activeSessionId}
            onSwitch={(id) => switchSession(id)}
            onCreate={() => createSession()}
            onDelete={(id) => deleteSession(id)}
            onRename={(id, title) => renameSession(id, title)}
          />
        ) : (
          <MemoryList memoryResult={memoryResult} />
        )}
      </div>
    </div>
  )
}

/** 相对时间格式化 */
function formatRelativeTime(ts: number): string {
  const diff = Date.now() - ts
  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return `${Math.floor(diff / 60000)}分钟前`
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}小时前`
  return `${Math.floor(diff / 86400000)}天前`
}

/** 会话来源标签：区分钉钉/飞书/Web */
function sourceLabel(source?: string): string | null {
  switch (source) {
    case 'dingtalk': return '钉钉'
    case 'feishu': return '飞书'
    default: return null  // web 来源不额外标记
  }
}

/** 会话列表 */
function SessionList({
  sessions, activeSessionId, onSwitch, onCreate, onDelete, onRename,
}: {
  sessions: SessionSummary[]
  activeSessionId: string | null
  onSwitch: (id: string) => void
  onCreate: () => void
  onDelete: (id: string) => void
  onRename: (id: string, title: string) => void
}) {
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')

  if (!sessions.length) {
    return (
      <div className="sidebar-empty-hint">
        暂无会话<br />
        <button className="btn btn-sm btn-primary" style={{ marginTop: 8 }} onClick={onCreate}>新建会话</button>
      </div>
    )
  }
  return (
    <div>
      <button className="btn btn-sm btn-primary" style={{ width: '100%', marginBottom: 8 }} onClick={onCreate}>+ 新建会话</button>
      {sessions.map(s => (
        <div
          key={s.session_id}
          className={`session-card${s.session_id === activeSessionId ? ' active' : ''}`}
          onClick={() => editingId !== s.session_id && onSwitch(s.session_id)}
        >
          {editingId === s.session_id ? (
            <input
              className="session-edit-input"
              value={editTitle}
              autoFocus
              onChange={e => setEditTitle(e.target.value)}
              onBlur={() => { onRename(s.session_id, editTitle); setEditingId(null) }}
              onKeyDown={e => { if (e.key === 'Enter') { onRename(s.session_id, editTitle); setEditingId(null) } }}
              onClick={e => e.stopPropagation()}
            />
          ) : (
            <div className="session-card-top">
              <MessageSquare size={13} className="session-card-icon" />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="session-title" onDoubleClick={() => { setEditingId(s.session_id); setEditTitle(s.title) }}>
                  {sourceLabel(s.source) && (
                    <span
                      style={{
                        display: 'inline-block',
                        fontSize: 10,
                        lineHeight: '14px',
                        padding: '0 5px',
                        marginRight: 6,
                        borderRadius: 4,
                        verticalAlign: 'middle',
                        color: 'hsl(var(--primary))',
                        background: 'hsl(var(--primary) / 0.12)',
                      }}
                    >{sourceLabel(s.source)}</span>
                  )}
                  {s.title || '未命名会话'}
                </div>
                <div className="session-meta">
                  {s.channel_user ? `${s.channel_user} · ` : ''}{formatRelativeTime(s.updated_at)}
                </div>
              </div>
              <button
                className="session-action-btn session-rename-btn"
                onClick={e => { e.stopPropagation(); setEditingId(s.session_id); setEditTitle(s.title) }}
                title="重命名"
              ><Pencil size={12} /></button>
              <button
                className="session-action-btn session-delete-btn"
                onClick={e => { e.stopPropagation(); onDelete(s.session_id) }}
                title="删除"
              ><X size={14} /></button>
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function MemoryList({ memoryResult }: { memoryResult: string | null }) {
  if (!memoryResult) {
    return (
      <div style={{ textAlign: 'center', padding: '16px 8px', color: 'hsl(var(--muted-foreground))', fontSize: 13 }}>
        记忆列表加载中...
      </div>
    )
  }
  if (memoryResult.includes('(记忆库为空)')) {
    return (
      <div style={{ textAlign: 'center', color: 'hsl(var(--muted-foreground))', fontSize: 13, padding: '20px 8px' }}>
        记忆库为空<br /><span style={{ fontSize: 11 }}>对话中让 Agent 记住信息</span>
      </div>
    )
  }
  const lines = memoryResult.split('\n').filter((l) => l.trim())
  return (
    <>
      {lines.map((line, i) => {
        const m = line.match(/^\s*-\s*\[(\w+)\]\s*(.+?)\s*\(keywords:\s*(.*?),\s*updated:\s*(.*?)\)\s*$/)
        if (m) {
          return (
            <div className="memory-card" key={i}>
              <div className="mem-title">{m[2]}</div>
              <div className="mem-meta">[{m[1]}] {m[3]} · {m[4]}</div>
            </div>
          )
        }
        return (
          <div className="memory-card" key={i}>
            <div className="mem-title">{line}</div>
          </div>
        )
      })}
    </>
  )
}

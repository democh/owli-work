/**
 * 通用右侧面板容器
 *
 * 从 uiStore / agentStore 读取状态，内部管理视图注册表。
 */
import { useRef, useEffect, useCallback, useState, lazy, Suspense, type ReactNode } from 'react'
import { X, GripVertical, Monitor, Terminal, Code, Database, Calendar, Send, Maximize2, Minimize2 } from 'lucide-react'
import { useUIStore } from '@/stores/uiStore'
import { useAgentStore } from '@/stores/agentStore'

const BrowserViewPanel = lazy(() => import('@/components/panel/BrowserViewPanel').then(m => ({ default: m.BrowserViewPanel })))
const SSHViewPanel = lazy(() => import('@/components/panel/SSHViewPanel').then(m => ({ default: m.SSHViewPanel })))
const CodePanel = lazy(() => import('@/components/panel/CodePanel').then(m => ({ default: m.CodePanel })))
const DatabasePanel = lazy(() => import('@/components/panel/DatabasePanel').then(m => ({ default: m.DatabasePanel })))
const CalendarPanel = lazy(() => import('@/components/calendar/CalendarPanel').then(m => ({ default: m.CalendarPanel })))
const ApiPanel = lazy(() => import('@/components/api/ApiPanel').then(m => ({ default: m.ApiPanel })))

export interface RightPanelViewDef {
  id: string
  label: string
  icon?: ReactNode
  render: () => ReactNode
}

const PANEL_VIEWS: RightPanelViewDef[] = [
  {
    id: 'browser',
    label: '浏览器',
    icon: <Monitor size={14} />,
    render: () => (
      <Suspense fallback={<div className="panel-loading">加载中...</div>}>
        <BrowserViewPanel />
      </Suspense>
    ),
  },
  {
    id: 'ssh',
    label: 'SSH',
    icon: <Terminal size={14} />,
    render: () => (
      <Suspense fallback={<div className="panel-loading">加载中...</div>}>
        <SSHViewPanel />
      </Suspense>
    ),
  },
  {
    id: 'code',
    label: 'Code',
    icon: <Code size={14} />,
    render: () => (
      <Suspense fallback={<div className="panel-loading">加载中...</div>}>
        <CodePanel />
      </Suspense>
    ),
  },
  {
    id: 'database',
    label: '数据库',
    icon: <Database size={14} />,
    render: () => (
      <Suspense fallback={<div className="panel-loading">加载中...</div>}>
        <DatabasePanel />
      </Suspense>
    ),
  },
  {
    id: 'calendar',
    label: '日历',
    icon: <Calendar size={14} />,
    render: () => (
      <Suspense fallback={<div className="panel-loading">加载中...</div>}>
        <CalendarPanel />
      </Suspense>
    ),
  },
  {
    id: 'api',
    label: 'API',
    icon: <Send size={14} />,
    render: () => (
      <Suspense fallback={<div className="panel-loading">加载中...</div>}>
        <ApiPanel />
      </Suspense>
    ),
  },
]

export function RightPanel() {
  const open = useUIStore((s) => s.rightPanelOpen)
  const activeView = useUIStore((s) => s.rightPanelView)
  const toggleRightPanel = useUIStore((s) => s.toggleRightPanel)
  const setRightPanelView = useUIStore((s) => s.setRightPanel)
  const openRightPanel = useUIStore((s) => s.openRightPanel)
  const chatAreaHidden = useUIStore((s) => s.chatAreaHidden)
  const toggleChatArea = useUIStore((s) => s.toggleChatArea)
  const browserActive = useAgentStore((s) => s.browserActive)
  const sshActive = useAgentStore((s) => s.sshActive)
  const dbActive = useAgentStore((s) => s.dbActive)
  const calendarActive = useAgentStore((s) => s.calendarActive)

  const activeSessionId = useAgentStore((s) => s.activeSessionId)

  const [panelWidth, setPanelWidth] = useState(() => Math.round(window.innerWidth * 0.7))
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null)
  const prevBrowserActive = useRef(false)
  const prevSshActive = useRef(false)
  const prevDbActive = useRef(false)
  const prevCalendarActive = useRef(false)

  // 会话切换时重置视图类型（不自动打开面板，由用户或工具联动触发）
  useEffect(() => {
    if (activeSessionId) {
      useUIStore.setState({ rightPanelView: 'browser' })
    }
  }, [activeSessionId])

  // 每个工具在各自「刚激活」的上升沿独立触发一次视图切换/弹出，
  // 即使面板已为其他工具打开也能正确联动（修复：此前用合并后的 forceOpen
  // 计算上升沿，先使用 SSH/DB 再打开浏览器时不会切换到浏览器视图）。
  // 激活持续期间允许用户手动关闭/切换，不再强制重开。
  useEffect(() => {
    if (sshActive && !prevSshActive.current) openRightPanel('ssh')
    prevSshActive.current = sshActive
  }, [sshActive, openRightPanel])

  useEffect(() => {
    if (browserActive && !prevBrowserActive.current) openRightPanel('browser')
    prevBrowserActive.current = browserActive
  }, [browserActive, openRightPanel])

  useEffect(() => {
    if (dbActive && !prevDbActive.current) openRightPanel('database')
    prevDbActive.current = dbActive
  }, [dbActive, openRightPanel])

  useEffect(() => {
    if (calendarActive && !prevCalendarActive.current) openRightPanel('calendar')
    prevCalendarActive.current = calendarActive
  }, [calendarActive, openRightPanel])

  const handleDragStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    dragRef.current = { startX: e.clientX, startWidth: panelWidth }

    const handleMove = (ev: MouseEvent) => {
      if (!dragRef.current) return
      const delta = dragRef.current.startX - ev.clientX
      const maxW = Math.round(window.innerWidth * 0.7)
      const newWidth = Math.max(320, Math.min(maxW, dragRef.current.startWidth + delta))
      setPanelWidth(newWidth)
    }

    const handleUp = () => {
      dragRef.current = null
      document.removeEventListener('mousemove', handleMove)
      document.removeEventListener('mouseup', handleUp)
    }

    document.addEventListener('mousemove', handleMove)
    document.addEventListener('mouseup', handleUp)
  }, [panelWidth])

  const toggleIcon =
    activeView === 'browser' ? <Monitor size={18} /> :
    activeView === 'ssh' ? <Terminal size={18} /> :
    activeView === 'code' ? <Code size={18} /> :
    activeView === 'database' ? <Database size={18} /> :
    activeView === 'calendar' ? <Calendar size={18} /> :
    activeView === 'api' ? <Send size={18} /> :
    <Monitor size={18} />

  const toggleTitle =
    activeView === 'browser' ? '打开浏览器面板' :
    activeView === 'ssh' ? '打开 SSH 面板' :
    activeView === 'code' ? '打开代码面板' :
    activeView === 'database' ? '打开数据库面板' :
    activeView === 'calendar' ? '打开日历面板' :
    activeView === 'api' ? '打开 API 测试面板' :
    '打开浏览器面板'

  // 展示所有视图（含 code 用于文件预览）
  const visibleViews = PANEL_VIEWS
  const currentView = visibleViews.find(v => v.id === activeView) || visibleViews[0]

  if (!open) {
    return (
      <button
        onClick={toggleRightPanel}
        className="right-panel-toggle-btn"
        title={toggleTitle}
      >
        {toggleIcon}
      </button>
    )
  }

  return (
    <div className="right-panel" style={{ width: panelWidth }}>
      {!chatAreaHidden && (
        <div className="right-panel-drag" onMouseDown={handleDragStart}>
          <GripVertical size={14} />
        </div>
      )}

      <div className="right-panel-header">
        <div className="right-panel-tabs">
          {visibleViews.map((view) => (
            <button
              key={view.id}
              className={`right-panel-tab ${currentView?.id === view.id ? 'active' : ''}`}
              onClick={() => {
                if (currentView?.id === view.id) {
                  // 点击已激活的标签页 → 关闭面板（互斥切换）
                  toggleRightPanel()
                } else {
                  // 点击其他标签页 → 切换视图
                  setRightPanelView(true, view.id)
                }
              }}
            >
              {view.icon}
              <span>{view.label}</span>
            </button>
          ))}
        </div>
        <div className="right-panel-actions">
          <button
            className="right-panel-maximize"
            onClick={toggleChatArea}
            title={chatAreaHidden ? '显示对话区域' : '隐藏对话区域'}
          >
            {chatAreaHidden ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
          </button>
          <button
            className="right-panel-close"
            onClick={toggleRightPanel}
            title="关闭面板"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      <div className="right-panel-content">
        {currentView?.render()}
      </div>
    </div>
  )
}

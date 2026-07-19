/**
 * 终端面板（增强版）
 *
 * 支持：
 * - 多终端 Tab 标签页
 * - xterm.js 连接后端 PTY
 * - 可拖拽调整高度（通过 react-resizable-panels 的 Separator）
 * - 终端关闭/新建
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import { Terminal as XTerm } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { X, Plus, TerminalSquare, ChevronDown, ChevronUp } from 'lucide-react'
import '@xterm/xterm/css/xterm.css'

const wsScheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
const wsUrl = import.meta.env.VITE_WS_URL?.replace('/ws/chat', '/ws/terminal') || `${wsScheme}://${window.location.hostname}:8000/ws/terminal`

interface TerminalSession {
  id: string
  term: XTerm
  fit: FitAddon
  ws: WebSocket | null
  container: HTMLDivElement | null
  sessionId: string | null
  connected: boolean
}

let sessionCounter = 0

export function TerminalPane({ onClose }: { onClose?: () => void }) {
  const [sessions, setSessions] = useState<TerminalSession[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [collapsed, setCollapsed] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const sessionsRef = useRef<TerminalSession[]>([])

  // 创建新终端会话
  const createSession = useCallback(() => {
    const id = `term-${++sessionCounter}`
    const term = new XTerm({
      fontSize: 13,
      fontFamily: "'JetBrains Mono', 'Fira Code', Menlo, monospace",
      cursorBlink: true,
      theme: { background: '#1e1e1e', foreground: '#d4d4d4', cursor: '#d4d4d4', selectionBackground: '#264f78' },
    })
    const fit = new FitAddon()
    term.loadAddon(fit)

    const session: TerminalSession = {
      id,
      term,
      fit,
      ws: null,
      container: null,
      sessionId: null,
      connected: false,
    }

    // 连接 WebSocket
    const ws = new WebSocket(wsUrl)
    session.ws = ws

    ws.onopen = () => {
      session.connected = true
      term.writeln('\x1b[32m终端已连接\x1b[0m')
      ws.send(JSON.stringify({ type: 'create', cwd: '.' }))
      setSessions(prev => prev.map(s => s.id === id ? { ...s, connected: true } : s))
    }

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data)
        if (msg.type === 'output' && msg.data) {
          term.write(msg.data)
        } else if (msg.type === 'session_created') {
          session.sessionId = msg.session_id
        }
      } catch {
        term.write(ev.data)
      }
    }

    ws.onerror = () => {
      term.writeln('\x1b[31m连接失败\x1b[0m')
    }

    ws.onclose = () => {
      session.connected = false
      term.writeln('\x1b[33m连接已关闭\x1b[0m')
      setSessions(prev => prev.map(s => s.id === id ? { ...s, connected: false } : s))
    }

    term.onData((data) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: 'input', session_id: session.sessionId, data }))
      }
    })

    sessionsRef.current = [...sessionsRef.current, session]
    setSessions(prev => [...prev, session])
    setActiveId(id)
  }, [])

  // 关闭终端会话
  const closeSession = useCallback((id: string) => {
    const session = sessionsRef.current.find(s => s.id === id)
    if (session) {
      if (session.ws) session.ws.close()
      session.term.dispose()
      sessionsRef.current = sessionsRef.current.filter(s => s.id !== id)
    }
    setSessions(prev => {
      const filtered = prev.filter(s => s.id !== id)
      if (activeId === id && filtered.length > 0) {
        setActiveId(filtered[0].id)
      }
      return filtered
    })
  }, [activeId])

  // 初始化第一个会话
  useEffect(() => {
    if (sessionsRef.current.length === 0) {
      createSession()
    }
  }, [createSession])

  // 挂载终端到 DOM
  useEffect(() => {
    if (!activeId || !containerRef.current) return
    const session = sessionsRef.current.find(s => s.id === activeId)
    if (!session || session.container) return

    // 隐藏所有容器
    sessionsRef.current.forEach(s => {
      if (s.container && s.container.parentElement) {
        s.container.style.display = 'none'
      }
    })

    // 创建新容器
    const div = document.createElement('div')
    div.className = 'terminal-container'
    div.style.height = '100%'
    containerRef.current.appendChild(div)
    session.term.open(div)
    session.fit.fit()
    session.container = div

    const ro = new ResizeObserver(() => {
      try {
        session.fit.fit()
        if (session.ws?.readyState === WebSocket.OPEN && session.term.cols && session.term.rows) {
          session.ws.send(JSON.stringify({
            type: 'resize',
            session_id: session.sessionId,
            cols: session.term.cols,
            rows: session.term.rows,
          }))
        }
      } catch { /* ignore */ }
    })
    ro.observe(div)

    return () => ro.disconnect()
  }, [activeId])

  // 切换 Tab 时显示/隐藏容器
  useEffect(() => {
    sessionsRef.current.forEach(s => {
      if (s.container) {
        s.container.style.display = s.id === activeId ? 'block' : 'none'
        if (s.id === activeId) {
          try { s.fit.fit() } catch { /* ignore */ }
        }
      }
    })
  }, [activeId])

  return (
    <div className={`terminal-pane ${collapsed ? 'collapsed' : ''}`}>
      <div className="terminal-header">
        <div className="terminal-tabs">
          {sessions.map((s) => (
            <span
              key={s.id}
              className={`terminal-tab ${s.id === activeId ? 'active' : ''}`}
              onClick={() => setActiveId(s.id)}
            >
              <TerminalSquare size={12} />
              Terminal {s.id.split('-')[1]}
              <span className={`terminal-dot ${s.connected ? 'connected' : 'disconnected'}`} />
              <button
                className="terminal-close-btn"
                onClick={(e) => { e.stopPropagation(); closeSession(s.id) }}
              >
                <X size={10} />
              </button>
            </span>
          ))}
          <button className="terminal-new-tab-btn" onClick={createSession} title="新建终端">
            <Plus size={12} />
          </button>
        </div>
        <div className="terminal-toolbar">
          <button
            className="terminal-collapse-btn"
            onClick={() => setCollapsed(!collapsed)}
            title={collapsed ? '展开' : '折叠'}
          >
            {collapsed ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
          {onClose && (
            <button
              className="terminal-close-panel-btn"
              onClick={onClose}
              title="关闭终端"
            >
              <X size={14} />
            </button>
          )}
        </div>
      </div>
      <div
        ref={containerRef}
        className="terminal-body"
        style={{ display: collapsed ? 'none' : 'block' }}
      />
    </div>
  )
}

/**
 * SSH 终端状态 Store
 *
 * 管理 SSH WebSocket 连接、多会话 Tab、终端输出路由。
 * 替代原 useSSH.ts，消除 ref 反模式。
 *
 * WebSocket 连接/重连逻辑由 lib/wsManager 通用模块管理。
 *
 * 特殊设计：
 * - 输出回调表（onOutputMap）保留在模块级，避免每帧触发 state 更新
 * - 输出缓冲（outputBuffer）解决 TerminalView 未挂载时的竞态
 */
import { create } from 'zustand'
import { subscribePanelEvent } from '@/hooks/usePanelBus'
import { createWSManager, type WSManager } from '@/lib/wsManager'

// ── 类型定义 ──

export interface SSHConfig {
  host: string
  port: number
  username: string
  password?: string
  key_path?: string
}

export interface SSHSessionInfo {
  sessionId: string
  host: string
  username: string
  alive: boolean
}

export interface SavedSSHConnection {
  id: string
  name: string
  host: string
  port: number
  username: string
  key_path: string
  auth_mode: 'password' | 'key'
  password: string
  saved_at: string
}

interface SSHState {
  connected: boolean
  sessions: SSHSessionInfo[]
  activeSessionId: string | null
  error: string | null
  // 连接历史
  savedConnections: SavedSSHConnection[]
  // actions
  connectSSH: (config: SSHConfig) => void
  disconnectSSH: (sessionId?: string) => void
  sendInput: (data: string, sessionId?: string) => void
  resize: (cols: number, rows: number, sessionId?: string) => void
  switchSession: (sessionId: string) => void
  clearError: () => void
  registerOutput: (sessionId: string, handler: (data: string) => void) => () => void
  // 连接历史 actions
  loadSavedConnections: () => Promise<void>
  deleteSavedConnection: (id: string) => Promise<void>
  reconnect: (savedConn: SavedSSHConnection, password?: string) => void
}

// ── 模块级状态 ──

// 输出回调表：sessionId -> callback（模块级，避免 state 开销）
const onOutputMap = new Map<string, (data: string) => void>()
// 输出缓冲：handler 未注册时缓存数据
// Bug-60: 添加最大缓冲条数限制，避免内存无限增长
const outputBuffer = new Map<string, string[]>()
const MAX_BUFFER_PER_SESSION = 1000

// ── WebSocket URL ──

const wsUrl = import.meta.env.VITE_SSH_WS_URL || `ws://${window.location.hostname}:8000/ws/ssh`

// wsManager 在 store 之后创建
let wsManager: WSManager

// ── Store ──

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

export const useSSHStore = create<SSHState>((set, get) => ({
  connected: false,
  sessions: [],
  activeSessionId: null,
  error: null,
  savedConnections: [],

  connectSSH: (config) => {
    wsManager.send({
      type: 'ssh_connect',
      host: config.host,
      port: config.port,
      username: config.username,
      password: config.password || undefined,
      key_path: config.key_path || undefined,
    })
  },

  disconnectSSH: (sessionId) => {
    wsManager.send({ type: 'ssh_disconnect', session_id: sessionId || get().activeSessionId })
  },

  sendInput: (data, sessionId) => {
    wsManager.send({ type: 'ssh_input', data, session_id: sessionId || get().activeSessionId })
  },

  resize: (cols, rows, sessionId) => {
    wsManager.send({ type: 'ssh_resize', cols, rows, session_id: sessionId || get().activeSessionId })
  },

  switchSession: (sessionId) => {
    set({ activeSessionId: sessionId })
    wsManager.send({ type: 'ssh_switch', session_id: sessionId })
  },

  clearError: () => {
    set({ error: null })
  },

  registerOutput: (sessionId, handler) => {
    onOutputMap.set(sessionId, handler)
    // 刷新缓冲区
    const buffered = outputBuffer.get(sessionId)
    if (buffered && buffered.length > 0) {
      for (const data of buffered) {
        handler(data)
      }
      outputBuffer.delete(sessionId)
    }
    return () => { onOutputMap.delete(sessionId) }
  },

  // ── 连接历史 ──

  loadSavedConnections: async () => {
    try {
      const resp = await fetch(`${API_BASE}/api/ssh/connections/list`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      set({ savedConnections: data.connections || [] })
    } catch {
      // 静默失败
    }
  },

  deleteSavedConnection: async (id) => {
    try {
      await fetch(`${API_BASE}/api/ssh/connections/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id }),
      })
      set((s) => ({
        savedConnections: s.savedConnections.filter((c) => c.id !== id),
      }))
    } catch {
      // ignore
    }
  },

  reconnect: (savedConn, password) => {
    get().connectSSH({
      host: savedConn.host,
      port: savedConn.port,
      username: savedConn.username,
      password: savedConn.auth_mode === 'key' ? undefined : (password || savedConn.password || ''),
      key_path: savedConn.auth_mode === 'key' ? savedConn.key_path : undefined,
    })
  },
}))

// ── WebSocket 管理器 ──

wsManager = createWSManager({
  url: wsUrl,
  reconnect: {
    baseDelay: 2000,
    backoffFactor: 2,
    maxDelay: 30000,
    maxAttempts: 0, // 无限重连
  },
  onOpen: (send) => {
    useSSHStore.setState({ connected: true, error: null })
    send({ type: 'ssh_list' })
  },
  onMessage: (event) => {
    switch ((event as { type: string }).type) {
      case 'ssh_connected': {
        const ev = event as { session_id: string; host?: string; username?: string }
        useSSHStore.setState((s) => {
          const exists = s.sessions.find((sess) => sess.sessionId === ev.session_id)
          if (exists) return { activeSessionId: ev.session_id }
          return {
            sessions: [...s.sessions, {
              sessionId: ev.session_id,
              host: ev.host || '',
              username: ev.username || '',
              alive: true,
            }],
            activeSessionId: ev.session_id,
            error: null,
          }
        })
        break
      }
      case 'ssh_output': {
        const ev = event as { session_id?: string; data?: string }
        if (ev.session_id && ev.data) {
          const handler = onOutputMap.get(ev.session_id)
          if (handler) {
            handler(ev.data)
          } else {
            if (!outputBuffer.has(ev.session_id)) {
              outputBuffer.set(ev.session_id, [])
            }
            const buf = outputBuffer.get(ev.session_id)!
            buf.push(ev.data)
            // Bug-60: 超过最大缓冲条数时丢弃最旧的数据
            if (buf.length > MAX_BUFFER_PER_SESSION) {
              buf.splice(0, buf.length - MAX_BUFFER_PER_SESSION)
            }
          }
        }
        break
      }
      case 'ssh_closed': {
        const ev = event as { session_id: string }
        useSSHStore.setState((s) => {
          const sessions = s.sessions.filter((sess) => sess.sessionId !== ev.session_id)
          let activeId = s.activeSessionId
          if (activeId === ev.session_id) {
            activeId = sessions.length > 0 ? sessions[sessions.length - 1].sessionId : null
          }
          return { sessions, activeSessionId: activeId }
        })
        break
      }
      case 'ssh_session_list': {
        const ev = event as { sessions?: Array<Record<string, unknown>> }
        if (ev.sessions) {
          useSSHStore.setState((s) => {
            const newSessions: SSHSessionInfo[] = ev.sessions!.map((sess) => ({
              sessionId: sess.session_id as string,
              host: sess.host as string,
              username: sess.username as string,
              alive: sess.alive as boolean,
            }))
            const stillExists = s.activeSessionId && newSessions.find((sess) => sess.sessionId === s.activeSessionId && sess.alive)
            const fallbackId = newSessions.find((sess) => sess.alive)?.sessionId || null
            return { sessions: newSessions, activeSessionId: stillExists ? s.activeSessionId : fallbackId }
          })
        }
        break
      }
      case 'ssh_error':
        useSSHStore.setState({ error: (event as { message: string }).message })
        break
    }
  },
  onClose: () => {
    useSSHStore.setState({ connected: false })
  },
  onError: () => {
    useSSHStore.setState({ error: 'SSH WebSocket 连接失败' })
  },
})

// ── PanelBus 订阅（模块级注册一次）──

subscribePanelEvent('ssh', (ev) => {
  // 面板打开时主动请求会话列表（确保同步）
  wsManager.send({ type: 'ssh_list' })
  // 刷新连接历史
  useSSHStore.getState().loadSavedConnections()
  // 如果事件携带 panelId（即 session_id），切换到对应 Tab
  if (ev.panelId) {
    useSSHStore.getState().switchSession(ev.panelId)
  }
})

// ── 初始化连接 ──

wsManager.connect()

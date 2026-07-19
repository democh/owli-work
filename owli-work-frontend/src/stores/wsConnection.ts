/**
 * WebSocket 单例连接 + 事件分发中心
 *
 * 职责：
 * 1. 管理主 WebSocket 连接生命周期（连接/重连/心跳）
 * 2. 接收 ServerEvent，分发到 chatStore / agentStore
 * 3. 发射 PanelBus 面板事件
 * 4. 提供 send / stop / reset / compress 等用户操作函数
 * 5. 16ms 事件批处理（减少高频流式事件的重渲染次数）
 *
 * WebSocket 连接/重连逻辑由 lib/wsManager 通用模块管理。
 */
import { create } from 'zustand'
import { emitPanelEvent } from '@/hooks/usePanelBus'
import { showToast } from '@/hooks/useToast'
import { useChatStore, nextTurnId } from './chatStore'
import { useAgentStore } from './agentStore'
import { useUIStore } from './uiStore'
import { useBrowserStore } from './browserStore'
// 副作用导入：确保 databaseStore 的 PanelBus 订阅在启动时即注册，
// 避免首个数据库事件在懒加载面板未挂载前丢失（无法回填/执行 SQL）。
import './databaseStore'
import { createWSManager, type WSManager } from '@/lib/wsManager'
import type {
  ChatTurn,
  ClientMessage,
  ConnectionStatus,
  ServerEvent,
  UploadedFileInfo,
} from '@/lib/types'

// ── 连接状态 Store ──

export const useConnectionStore = create<{ status: ConnectionStatus; historyRequested: boolean }>(() => ({
  status: 'connecting',
  historyRequested: false,
}))

// ── WebSocket URL ──

// Bug-11 fix: 根据页面协议自动选择 ws/wss
const wsScheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
const wsUrl = import.meta.env.VITE_WS_URL || `${wsScheme}://${window.location.hostname}:8000/ws/chat`

// wsManager 在后面创建（函数引用 wsManager.send，但实际调用在连接回调中，此时已赋值）
let wsManager: WSManager

/** 底层发送：通过 WebSocket 管理器发送消息 */
function rawSend(msg: ClientMessage): void {
  wsManager.send(msg)
}

// ── 事件分发 ──

// 批量事件收集（16ms 内的事件合并为一次 set）
let batchBuffer: ServerEvent[] = []
let batchTimer: ReturnType<typeof setTimeout> | undefined

// 日历图标 SVG（lucide Calendar）
const CALENDAR_ICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/><path d="M8 2v4"/><path d="M16 2v4"/></svg>'

/**
 * 日历工具结果 toast 通知：解析工具返回 JSON，显示可点击联动的 toast。
 * 仅对变更类工具（add/update/delete）显示 toast，查询类（list）不显示。
 */
function _showCalendarToast(toolName: string, resultStr: string): void {
  // 仅对变更类工具显示 toast
  if (toolName === 'calendar_list_events') return

  let parsed: { success?: boolean; event?: { title?: string }; error?: string; deleted?: string } = {}
  try {
    parsed = JSON.parse(resultStr)
  } catch {
    return
  }

  const openCalendar = () => useUIStore.getState().openRightPanel('calendar')

  if (!parsed.success) {
    showToast({
      message: `日历操作失败: ${parsed.error || '未知错误'}`,
      type: 'error',
      duration: 5000,
    })
    return
  }

  if (toolName === 'calendar_add_event') {
    const title = parsed.event?.title || '新行程'
    showToast({
      message: `行程已添加: ${title}`,
      type: 'success',
      actionLabel: '查看日历',
      onClick: openCalendar,
      iconSvg: CALENDAR_ICON_SVG,
    })
  } else if (toolName === 'calendar_update_event') {
    const title = parsed.event?.title || '行程'
    showToast({
      message: `行程已更新: ${title}`,
      type: 'info',
      actionLabel: '查看日历',
      onClick: openCalendar,
      iconSvg: CALENDAR_ICON_SVG,
    })
  } else if (toolName === 'calendar_delete_event') {
    showToast({
      message: '行程已删除',
      type: 'warning',
      actionLabel: '查看日历',
      onClick: openCalendar,
      iconSvg: CALENDAR_ICON_SVG,
    })
  }
}

/** 桥接浏览器事件到 browserStore。
 *
 * Chat WS 收到的 browser_started / browser_closed / browser_action_result 等事件
 * 同时同步到 browserStore，避免 Browser WS 延迟连接（面板懒加载后才 mount）
 * 导致 browser_started 事件丢失、sessionActive 恒为 false 的问题。
 * browser_frame / browser_marks 仍仅通过 Browser WS 推送（大数据不走 Chat WS）。
 */
function _bridgeBrowserEvents(ev: ServerEvent): void {
  switch (ev.type) {
    case 'browser_started': {
      useBrowserStore.setState({
        sessionActive: true,
        currentUrl: ev.url || '',
        currentTitle: ev.title || '',
        operations: [],
        marks: [],
        error: null,
      })
      break
    }
    case 'browser_closed':
      useBrowserStore.setState({
        sessionActive: false,
        hasFrame: false,
        frameTick: 0,
        currentUrl: '',
        currentTitle: '',
        marks: [],
      })
      break
    case 'browser_action_result': {
      const state = useBrowserStore.getState()
      const newOps = [
        ...state.operations,
        {
          timestamp: Date.now(),
          action: ev.action || '',
          params: {},
          detail: ev.detail,
        },
      ]
      const MAX_OPS = 100
      const ops = newOps.length > MAX_OPS ? newOps.slice(newOps.length - MAX_OPS) : newOps
      useBrowserStore.setState({
        currentUrl: ev.url || state.currentUrl,
        currentTitle: ev.title || state.currentTitle,
        operations: ops,
      })
      break
    }
    case 'browser_state': {
      useBrowserStore.setState({
        currentUrl: ev.url || useBrowserStore.getState().currentUrl,
        currentTitle: ev.title || useBrowserStore.getState().currentTitle,
      })
      break
    }
    case 'browser_error': {
      useBrowserStore.setState({ error: ev.message || '未知错误' })
      break
    }
    default:
      break
  }
}

/** 路由面板相关事件到 PanelBus */
function routePanelEvents(ev: ServerEvent): void {
  switch (ev.type) {
    case 'ssh_tool_connected':
      emitPanelEvent({ type: 'panel_open', panelType: 'ssh', panelId: (ev as { session_id?: string }).session_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'ssh_tool_disconnected':
      emitPanelEvent({ type: 'panel_close', panelType: 'ssh', panelId: (ev as { session_id?: string }).session_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'ssh_tool_exec':
      emitPanelEvent({ type: 'panel_open', panelType: 'ssh', panelId: (ev as { session_id?: string }).session_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'ssh_tool_result':
      emitPanelEvent({ type: 'panel_update', panelType: 'ssh', panelId: (ev as { session_id?: string }).session_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'browser_started':
      emitPanelEvent({ type: 'panel_open', panelType: 'browser', meta: ev as unknown as Record<string, unknown> })
      break
    case 'browser_closed':
      emitPanelEvent({ type: 'panel_close', panelType: 'browser' })
      break
    case 'file_opened':
      emitPanelEvent({ type: 'panel_open', panelType: ev.editor_type, panelId: ev.path })
      // Agent 打开文件时切换到 Code 视图
      useUIStore.getState().openRightPanel('code')
      break
    case 'file_written':
    case 'file_edited': {
      const editorType = /\.(md|markdown)$/i.test(ev.path) ? 'md' : 'code'
      const op = ev.type === 'file_edited' ? 'edit' : 'write'
      const created = ev.type === 'file_written' ? (ev as { created?: boolean }).created : false
      // 改为 panel_open：Agent 写/改文件时自动弹出编辑器并聚焦；
      // meta 携带 op/created/added/deleted 供 editorStore 判定是否自动进入 Diff 视图。
      emitPanelEvent({
        type: 'panel_open',
        panelType: editorType,
        panelId: ev.path,
        meta: { op, created, added: ev.added, deleted: ev.deleted },
      })
      // 写入/编辑文件时自动切换右侧面板到 Code 视图
      useUIStore.getState().openRightPanel('code')
      break
    }
    case 'file_change': {
      // Code Agent 结构化 file_change 事件（含 diff）：存储 diff 供前端渲染
      const editorType = /\.(md|markdown)$/i.test(ev.path) ? 'md' : 'code'
      emitPanelEvent({
        type: 'panel_open',
        panelType: editorType,
        panelId: ev.path,
        meta: { op: ev.operation, diff: ev.diff, added: ev.additions, deleted: ev.deletions },
      })
      useUIStore.getState().openRightPanel('code')
      // 同步到 ChangesStore 供 Changes 汇总面板使用
      try {
        import('@/components/panel/ChangesPanel').then(({ useChangesStore }) => {
          useChangesStore.getState().addChange({
            path: ev.path,
            operation: ev.operation,
            additions: ev.additions ?? 0,
            deletions: ev.deletions ?? 0,
          })
        })
      } catch { /* lazy load failure is non-critical */ }
      break
    }
    case 'db_connected':
      emitPanelEvent({ type: 'panel_open', panelType: 'db', panelId: ev.connection_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'db_query_result':
      emitPanelEvent({ type: 'panel_update', panelType: 'db', panelId: ev.connection_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'db_disconnected':
      emitPanelEvent({ type: 'panel_close', panelType: 'db', panelId: ev.connection_id, meta: ev as unknown as Record<string, unknown> })
      break
    case 'tool_call': {
      // Agent 调用 calendar_* 工具时，通知日历面板打开
      const callName = (ev as { name?: string }).name || ''
      if (callName.startsWith('calendar_')) {
        emitPanelEvent({ type: 'panel_open', panelType: 'calendar', meta: { tool: callName } })
      }
      break
    }
    case 'tool_result': {
      // Agent 调用 calendar_* 工具后，自动刷新日历面板数据 + 显示 toast 通知
      const toolName = (ev as { name?: string }).name || ''
      if (toolName.startsWith('calendar_')) {
        emitPanelEvent({ type: 'panel_update', panelType: 'calendar', meta: { tool: toolName } })
        // 显示日历操作 toast 通知（可点击联动到日历面板）
        _showCalendarToast(toolName, (ev as { result?: string }).result || '')
      }
      break
    }
    default:
      break
  }
}

/** 事件分发主函数 */
function dispatchEvent(ev: ServerEvent): void {
  // 1. 特殊事件：立即处理
  if (ev.type === 'conversation_history') {
    // llm_messages 仅供上下文恢复，不参与渲染；忽略
    return
  }
  if (ev.type === 'skill_updated') {
    rawSend({ type: 'skill_list' })
    return
  }
  // session_switched: 立即处理（不进批量缓冲区），直接载入权威 turns + 触发视图刷新
  if (ev.type === 'session_switched') {
    useChatStore.getState().handleEvent(ev)
    useAgentStore.getState().handleEvent(ev)
    useUIStore.setState({ rightPanelView: 'browser' })
    return
  }
  // turn_complete 携带 chat session_id：防切换竞态串台，非当前查看会话则丢弃
  // （后端 event_hub 已按 sessionId 隔离，此处为切换瞬间的防御性校验）
  if (ev.type === 'turn_complete') {
    const { activeSessionId } = useAgentStore.getState()
    const evSid = (ev as { session_id?: string }).session_id
    if (activeSessionId && evSid && evSid !== activeSessionId) {
      return
    }
  }
  // done 事件后自动刷新 session 列表
  if (ev.type === 'done') {
    setTimeout(() => {
      rawSend({ type: 'session_list' })
    }, 500)
  }
  // Bug-fix: session_created 事件后自动选中新建的会话(避免无限循环)
  if (ev.type === 'session_created') {
    const { activeSessionId } = useAgentStore.getState()
    if (activeSessionId !== ev.session_id) {
      // 关键修复: 先设置 activeSessionId，防止后续 session_list 再次触发切换
      const { handleEvent } = useAgentStore.getState()
      handleEvent({ type: 'session_created', session_id: ev.session_id, title: ev.title || '新会话' })
      // 然后切换到新创建的会话
      rawSend({ type: 'session_switch', session_id: ev.session_id })
    }
  }
  // Bug-fix: session_list 事件后,如果当前没有激活的会话,优先恢复上次查看的会话
  if (ev.type === 'session_list' && ev.sessions.length > 0) {
    const { activeSessionId } = useAgentStore.getState()
    // 检查 activeSessionId 是否仍存在于会话列表中（重连时可能已被删除）
    if (activeSessionId && !ev.sessions.some((s) => s.session_id === activeSessionId)) {
      useAgentStore.setState({ activeSessionId: null })
    }
    const currentActive = useAgentStore.getState().activeSessionId
    if (!currentActive) {
      // 刷新后恢复：优先切换到上次查看的会话（从 localStorage 读取）
      let lastSessionId: string | null = null
      try { lastSessionId = localStorage.getItem('lastActiveSessionId') } catch {}
      // 检查上次会话是否仍存在于列表中
      const lastExists = lastSessionId
        ? ev.sessions.some((s) => s.session_id === lastSessionId)
        : false
      const targetId = lastExists
        ? lastSessionId!
        : ev.sessions[ev.sessions.length - 1].session_id  // fallback: 最新的会话
      rawSend({ type: 'session_switch', session_id: targetId })
    }
  }
  // 首次连接且无会话时自动创建新会话
  if (ev.type === 'session_list' && ev.sessions.length === 0) {
    const { activeSessionId } = useAgentStore.getState()
    if (!activeSessionId) {
      rawSend({ type: 'session_create' })
    }
  }

  // 2. PanelBus 路由
  routePanelEvents(ev)

  // 2.5 桥接浏览器事件到 browserStore（Chat WS → browserStore 直接同步）
  _bridgeBrowserEvents(ev)

  // 3. 批量收集事件，16ms 后 flush（减少高频流式事件的重渲染）
  batchBuffer.push(ev)
  if (!batchTimer) {
    batchTimer = setTimeout(() => {
      const batch = batchBuffer
      batchBuffer = []
      batchTimer = undefined
      if (batch.length === 1) {
        useChatStore.getState().handleEvent(batch[0])
        useAgentStore.getState().handleEvent(batch[0])
      } else if (batch.length > 1) {
        useChatStore.getState().handleBatchEvents(batch)
        // agentStore 没有 batch 方法，逐个处理
        for (const ev of batch) {
          useAgentStore.getState().handleEvent(ev)
        }
      }
    }, 16)
  }
}

// ── 用户操作函数 ──

/** 发送聊天消息 */
export function sendMessage(content: string, files?: UploadedFileInfo[]): void {
  if (!content.trim() || useChatStore.getState().busy) return
  
  // Bug-fix: 发送消息前检查是否有激活的会话，如果没有则自动创建
  const { activeSessionId } = useAgentStore.getState()
  if (!activeSessionId) {
    // 自动创建新会话
    rawSend({ type: 'session_create' })
    // 等待 session_created 事件后再发送消息（通过 setTimeout 确保顺序）
    setTimeout(() => {
      _sendActualMessage(content, files)
    }, 100)
    return
  }
  
  _sendActualMessage(content, files)
}

/** 实际发送消息的内部函数 */
function _sendActualMessage(content: string, files?: UploadedFileInfo[]): void {
  const userTurn: ChatTurn = {
    id: nextTurnId(),
    role: 'user',
    created_at: Date.now(),
    content: content.trim(),
    files: files && files.length > 0 ? files : undefined,
  }
  useChatStore.getState().sendUserTurn(userTurn)
  rawSend({ type: 'message', content: content.trim(), files })
}

/** 停止当前任务 */
export function stopAgent(): void {
  rawSend({ type: 'stop' })
}

/** 重置对话 */
export function resetChat(): void {
  rawSend({ type: 'reset' })
  useChatStore.getState().reset()
  useAgentStore.getState().reset()
}

/** 压缩上下文 */
export function compressContext(): void {
  rawSend({ type: 'compress' })
}

/** 刷新记忆列表 */
export function refreshMemory(): void {
  rawSend({ type: 'memory_list' })
}

/** 切换技能启用/禁用 */
export function toggleSkill(name: string, enabled: boolean): void {
  rawSend({ type: enabled ? 'skill_enable' : 'skill_disable', name })
}

/** 确认/拒绝工具调用 */
export function confirmAction(requestId: string, decision: 'approve' | 'reject'): void {
  rawSend({ type: 'confirm', request_id: requestId, decision })
}

/** 重试消息：找到该 turn 前的用户 turn 重新发送 */
export function retryMessage(turnId: string): void {
  const { turns, busy } = useChatStore.getState()
  const idx = turns.findIndex((t) => t.id === turnId)
  if (idx < 0 || busy) return
  for (let i = idx - 1; i >= 0; i--) {
    if (turns[i].role === 'user') {
      const content = turns[i].content ?? ''
      rawSend({ type: 'message', content })
      const userTurn: ChatTurn = { id: nextTurnId(), role: 'user', created_at: Date.now(), content }
      useChatStore.getState().sendUserTurn(userTurn)
      return
    }
  }
}

// ── 会话操作 ──

export function createSession(): void {
  rawSend({ type: 'session_create' })
}
export function switchSession(id: string): void {
  rawSend({ type: 'session_switch', session_id: id })
}
export function deleteSession(id: string): void {
  // Bug-12 fix: 删除活跃会话时自动跳转到其他会话
  const state = useAgentStore.getState()
  const activeSessionId = state.activeSessionId
  const sessions = state.sessions
  // 乐观更新：立即从列表中移除被删除的会话
  useAgentStore.setState({
    sessions: sessions.filter((s) => s.session_id !== id),
  })
  rawSend({ type: 'session_delete', session_id: id })
  if (activeSessionId === id) {
    const next = sessions.find((s) => s.session_id !== id)
    if (next) {
      rawSend({ type: 'session_switch', session_id: next.session_id })
    } else {
      // 删除的是最后一个会话，清空对话内容与活跃会话状态
      useAgentStore.setState({ activeSessionId: null })
      useChatStore.getState().reset()
    }
  }
}
export function renameSession(id: string, title: string): void {
  // 乐观更新：立即更新列表中的会话标题
  const state = useAgentStore.getState()
  const updated = state.sessions.map((s) =>
    s.session_id === id ? { ...s, title } : s
  )
  useAgentStore.setState({ sessions: updated })
  rawSend({ type: 'session_rename', session_id: id, title })
}
export function refreshSessions(): void {
  rawSend({ type: 'session_list' })
}

// ── WebSocket 管理器 ──

wsManager = createWSManager({
  url: wsUrl,
  reconnect: {
    baseDelay: 2000,
    backoffFactor: 1.5,
    maxDelay: 30000,
    maxAttempts: 0,  // 无限重连，不再放弃
  },
  onOpen: () => {
    useConnectionStore.setState({ status: 'connected' })
    // 重连后主动恢复上次活跃会话，确保后端 Agent 实例的 LLM 上下文同步。
    const { activeSessionId } = useAgentStore.getState()
    if (activeSessionId) {
      // 重连：恢复之前已知有效的活跃会话
      rawSend({ type: 'session_switch', session_id: activeSessionId })
    }
    // 请求会话列表（首次连接时自动恢复或创建）
    rawSend({ type: 'session_list' })
  },
  onMessage: (data, send) => {
    const event = data as ServerEvent
    // 心跳响应
    if ((event as { type: string }).type === 'ping') {
      send({ type: 'pong' })
      return
    }
    dispatchEvent(event)
  },
  onClose: () => {
    useConnectionStore.setState({ status: 'reconnecting' })
  },
  onError: () => {
    useConnectionStore.setState({ status: 'reconnecting' })
  },
  onMaxReconnect: () => {
    useConnectionStore.setState({ status: 'disconnected' })
  },
})

// ── 初始化连接 ──

wsManager.connect()

// Bug-13 fix: Vite HMR 时清理旧连接，避免重复连接和事件分发混乱
if (import.meta.hot) {
  import.meta.hot.dispose(() => {
    wsManager.dispose()
  })
}

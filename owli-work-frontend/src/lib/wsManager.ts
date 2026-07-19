/**
 * 通用 WebSocket 管理器
 *
 * 封装连接生命周期、指数退避重连、消息路由。
 * 各 Store 通过 createWSManager() 创建实例，提供 onMessage 回调即可。
 *
 * 功能：
 * - 连接管理（含 connId 防止 stale connection 回调）
 * - 可配置的指数退避重连（baseDelay / backoffFactor / maxDelay / maxAttempts）
 * - maxAttempts 后可选切换低频重连（lowFreqDelay）
 * - JSON 消息自动解析 + 错误处理
 * - dispose() 用于模块卸载时清理
 */

export interface ReconnectConfig {
  baseDelay: number
  backoffFactor: number
  maxDelay: number
  maxAttempts: number       // 0 = unlimited
  lowFreqDelay?: number     // after maxAttempts, switch to this interval (if set)
}

export const DEFAULT_RECONNECT: ReconnectConfig = {
  baseDelay: 2000,
  backoffFactor: 2,
  maxDelay: 30000,
  maxAttempts: 0,  // unlimited by default
}

export interface WSManagerOptions {
  url: string
  reconnect?: Partial<ReconnectConfig>
  onOpen?: (send: (msg: Record<string, unknown>) => void) => void
  onMessage?: (data: unknown, send: (msg: Record<string, unknown>) => void) => void
  onClose?: () => void
  onError?: () => void
  onReconnecting?: (attempt: number) => void
  onMaxReconnect?: () => void
}

export interface WSManager {
  connect: () => void
  send: (msg: Record<string, unknown>) => void
  getReadyState: () => number
  dispose: () => void
}

export function createWSManager(opts: WSManagerOptions): WSManager {
  const config: ReconnectConfig = { ...DEFAULT_RECONNECT, ...opts.reconnect }
  let wsRef: WebSocket | null = null
  let connId = 0
  let reconnectAttempts = 0
  let disposed = false
  let pendingMessages: Record<string, unknown>[] = []
  const MAX_PENDING = 100

  function send(msg: Record<string, unknown>): void {
    if (wsRef?.readyState === WebSocket.OPEN) {
      wsRef.send(JSON.stringify(msg))
    } else {
      // 缓存消息，重连后自动发送（限制队列长度）
      if (pendingMessages.length < MAX_PENDING) {
        pendingMessages.push(msg)
      }
    }
  }

  function getReconnectDelay(): number {
    return Math.min(
      config.baseDelay * Math.pow(config.backoffFactor, reconnectAttempts),
      config.maxDelay
    )
  }

  function scheduleReconnect(): void {
    if (disposed) return
    if (config.maxAttempts > 0 && reconnectAttempts >= config.maxAttempts) {
      opts.onMaxReconnect?.()
      if (config.lowFreqDelay) {
        // Switch to low-frequency reconnect
        void setTimeout(connect, config.lowFreqDelay)
      }
      // else: stop reconnecting
      return
    }
    const delay = getReconnectDelay()
    reconnectAttempts++
    opts.onReconnecting?.(reconnectAttempts)
    void setTimeout(connect, delay)
  }

  function connect(): void {
    if (disposed) return
    if (wsRef?.readyState === WebSocket.OPEN ||
        wsRef?.readyState === WebSocket.CONNECTING) {
      return
    }

    connId++
    const myId = connId

    const ws = new WebSocket(opts.url)
    wsRef = ws

    ws.onopen = () => {
      if (myId !== connId) return
      reconnectAttempts = 0
      // 发送缓存的消息
      while (pendingMessages.length > 0 && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(pendingMessages.shift()!))
      }
      opts.onOpen?.(send)
    }

    ws.onmessage = (e) => {
      if (myId !== connId) return
      try {
        const data = JSON.parse(e.data)
        opts.onMessage?.(data, send)
      } catch (err) {
        console.error(`[WSManager] parse error for ${opts.url}:`, err)
      }
    }

    ws.onclose = () => {
      if (myId !== connId) return
      wsRef = null
      opts.onClose?.()
      scheduleReconnect()
    }

    ws.onerror = () => {
      if (myId !== connId) return
      opts.onError?.()
    }
  }

  function getReadyState(): number {
    return wsRef?.readyState ?? WebSocket.CLOSED
  }

  function dispose(): void {
    disposed = true
    if (wsRef) {
      wsRef.onclose = null
      wsRef.close()
      wsRef = null
    }
  }

  return { connect, send, getReadyState, dispose }
}

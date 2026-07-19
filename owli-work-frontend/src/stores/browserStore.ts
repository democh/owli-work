/**
 * 浏览器自动化状态 Store
 *
 * 管理浏览器 WebSocket 连接、帧渲染、操作日志、录制回放。
 * 替代原 useBrowser.ts，帧数据仍保留在模块级变量中避免 state 开销。
 *
 * WebSocket 连接/重连逻辑由 lib/wsManager 通用模块管理。
 */
import { create } from 'zustand'
import { createWSManager, type WSManager } from '@/lib/wsManager'

// ── 类型定义 ──

export interface RecordedOperation {
  timestamp: number
  action: string
  params: Record<string, unknown>
  detail?: string
}

export interface RecordingSummary {
  id: string
  name: string
  start_time: number
  end_time: number
  duration: number
  action_count: number
}

// Set-of-Marks 编号标注（视觉模式下由后端广播）
export interface BrowserMark {
  mark: number
  bbox: { x: number; y: number; width: number; height: number }
  center?: { x: number; y: number }
  role?: string
  name?: string
  text?: string
}

// 模块级帧数据存储（避免每帧触发 React state 更新）
let _latestFrameData: string | null = null

const MAX_OPERATIONS = 100

interface BrowserState {
  connected: boolean
  sessionActive: boolean
  currentUrl: string
  currentTitle: string
  frameTick: number
  hasFrame: boolean
  frameSize: { width: number; height: number }
  operations: RecordedOperation[]
  recordings: RecordingSummary[]
  replaying: boolean
  replayProgress: { current: number; total: number }
  error: string | null
  // Set-of-Marks 编号标注
  marks: BrowserMark[]
  showMarks: boolean
  // actions
  open: (url: string) => void
  close: () => void
  action: (actionName: string, params: Record<string, unknown>) => void
  toggleMarks: () => void
  startReplay: (recordingId: string, speed?: number) => void
  pauseReplay: () => void
  resumeReplay: () => void
  stopReplay: () => void
  setReplaySpeed: (speed: number) => void
  listRecordings: () => void
  deleteRecording: (recordingId: string) => void
}

// ── WebSocket URL ──

const wsUrl = import.meta.env.VITE_BROWSER_WS_URL || `ws://${window.location.hostname}:8000/ws/browser`

// wsManager 在 store 之后创建（actions 引用 wsManager.send）
let wsManager: WSManager

// ── Store ──

export const useBrowserStore = create<BrowserState>(() => ({
  connected: false,
  sessionActive: false,
  currentUrl: '',
  currentTitle: '',
  frameTick: 0,
  hasFrame: false,
  frameSize: { width: 1280, height: 720 },
  operations: [],
  recordings: [],
  replaying: false,
  replayProgress: { current: 0, total: 0 },
  error: null,
  marks: [],
  showMarks: true,

  open: (url) => wsManager.send({ type: 'browser_start', url }),
  close: () => wsManager.send({ type: 'browser_stop' }),
  action: (actionName, params) => wsManager.send({ type: 'browser_action', action: actionName, params }),
  toggleMarks: () => useBrowserStore.setState((s) => ({ showMarks: !s.showMarks })),
  startReplay: (recordingId, speed) => wsManager.send({ type: 'replay_start', recording_id: recordingId, speed: speed || 1.0 }),
  pauseReplay: () => wsManager.send({ type: 'replay_pause' }),
  resumeReplay: () => wsManager.send({ type: 'replay_resume' }),
  stopReplay: () => wsManager.send({ type: 'replay_stop' }),
  setReplaySpeed: (speed) => wsManager.send({ type: 'replay_speed', speed }),
  listRecordings: () => wsManager.send({ type: 'recording_list' }),
  deleteRecording: (recordingId) => wsManager.send({ type: 'recording_delete', recording_id: recordingId }),
}))

// ── WebSocket 管理器 ──

wsManager = createWSManager({
  url: wsUrl,
  reconnect: {
    baseDelay: 2000,
    backoffFactor: 2,
    maxDelay: 30000,
    maxAttempts: 20,
  },
  onOpen: () => {
    useBrowserStore.setState({ connected: true, error: null })
  },
  onMessage: (event) => {
    const state = useBrowserStore.getState()

    switch ((event as { type: string }).type) {
      case 'browser_frame':
        _latestFrameData = (event as { data: string }).data
        useBrowserStore.setState((s) => ({
          frameTick: s.frameTick + 1,
          hasFrame: true,
          frameSize: { width: (event as { width?: number }).width || 1280, height: (event as { height?: number }).height || 720 },
        }))
        break
      case 'browser_started':
        useBrowserStore.setState({
          sessionActive: true,
          currentUrl: (event as { url?: string }).url || '',
          currentTitle: (event as { title?: string }).title || '',
          operations: [],
          marks: [],
          error: null,
        })
        break
      case 'browser_closed':
        _latestFrameData = null
        useBrowserStore.setState({
          sessionActive: false,
          hasFrame: false,
          frameTick: 0,
          currentUrl: '',
          currentTitle: '',
          marks: [],
        })
        break
      case 'browser_marks':
        useBrowserStore.setState({
          marks: (event as { marks?: BrowserMark[] }).marks || [],
        })
        break
      case 'browser_action_result': {
        const ev = event as { action?: string; detail?: string; url?: string; title?: string }
        const newOps = [
          ...state.operations,
          {
            timestamp: Date.now(),
            action: ev.action || '',
            params: {},
            detail: ev.detail,
          },
        ]
        const ops = newOps.length > MAX_OPERATIONS
          ? newOps.slice(newOps.length - MAX_OPERATIONS)
          : newOps
        useBrowserStore.setState({
          currentUrl: ev.url || state.currentUrl,
          currentTitle: ev.title || state.currentTitle,
          operations: ops,
        })
        break
      }
      case 'browser_state':
        useBrowserStore.setState({
          currentUrl: (event as { url: string }).url,
          currentTitle: (event as { title: string }).title,
        })
        break
      case 'replay_progress':
        useBrowserStore.setState({
          replaying: true,
          replayProgress: { current: (event as { current: number }).current, total: (event as { total: number }).total },
        })
        break
      case 'replay_done':
        useBrowserStore.setState({
          replaying: false,
          replayProgress: { current: 0, total: 0 },
        })
        break
      case 'recording_list':
        useBrowserStore.setState({ recordings: (event as { recordings?: RecordingSummary[] }).recordings || [] })
        break
      case 'recording_deleted':
        if (!(event as { success: boolean }).success) {
          useBrowserStore.setState({ error: (event as { error?: string }).error || '删除录制失败' })
        }
        break
      case 'browser_error':
        useBrowserStore.setState({ error: (event as { message: string }).message })
        break
    }
  },
  onClose: () => {
    useBrowserStore.setState({ connected: false })
  },
  onError: () => {
    useBrowserStore.setState({ error: '浏览器 WebSocket 连接失败' })
  },
  onMaxReconnect: () => {
    useBrowserStore.setState({ error: '浏览器连接已断开，请刷新页面重试' })
  },
})

// Bug-59: 延迟连接，避免模块加载时即建立 WebSocket 连接
// 改为在 BrowserViewPanel 首次挂载时调用 connectBrowser()
let _browserWsConnected = false

export function connectBrowser(): void {
  if (_browserWsConnected) return
  _browserWsConnected = true
  wsManager.connect()
}

/** 获取最新帧数据（从模块变量读取，避免 state 开销） */
export function getBrowserFrame(): string | null {
  return _latestFrameData
}

/**
 * 通用面板事件总线（PanelBus）
 *
 * 解耦 LLM 工具事件与面板组件：
 * - useAgent 识别面板相关事件 → emitPanelEvent 发布
 * - 各面板组件 subscribePanelEvent 订阅自己关心的事件
 *
 * 面向扩展：新增面板类型只需注册新的 panelType，无需修改 App.tsx 核心逻辑。
 */

// 面板类型枚举（可扩展）
export type PanelType = 'ssh' | 'browser' | 'code' | 'md' | 'db' | 'calendar' | 'api'

// 通用面板事件
export interface PanelEvent {
  type: 'panel_open' | 'panel_close' | 'panel_update'
  panelType: PanelType
  panelId?: string
  meta?: Record<string, unknown>
}

// 订阅回调类型
type PanelEventHandler = (event: PanelEvent) => void

// 全局订阅表（模块级单例，跨组件共享）
const listeners = new Map<string, Set<PanelEventHandler>>()

// 特殊 key：监听所有面板类型
const ALL_KEY = '__all__'

/**
 * 订阅面板事件。
 * @param panelType 面板类型，传 '*' 监听所有类型
 * @param handler 事件处理回调
 * @returns 取消订阅函数
 */
export function subscribePanelEvent(
  panelType: PanelType | '*',
  handler: PanelEventHandler
): () => void {
  const key = panelType === '*' ? ALL_KEY : panelType
  if (!listeners.has(key)) {
    listeners.set(key, new Set())
  }
  listeners.get(key)!.add(handler)

  return () => {
    listeners.get(key)?.delete(handler)
  }
}

/**
 * 发布面板事件。
 * 通知所有订阅了该 panelType 以及 '*' 的监听者。
 */
export function emitPanelEvent(event: PanelEvent): void {
  // 通知特定类型的监听者
  const typeListeners = listeners.get(event.panelType)
  if (typeListeners) {
    for (const handler of typeListeners) {
      try {
        handler(event)
      } catch (e) {
        console.error('[PanelBus] handler error:', e)
      }
    }
  }

  // 通知全局监听者
  const allListeners = listeners.get(ALL_KEY)
  if (allListeners) {
    for (const handler of allListeners) {
      try {
        handler(event)
      } catch (e) {
        console.error('[PanelBus] global handler error:', e)
      }
    }
  }
}

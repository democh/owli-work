/**
 * 日历行程状态 Store
 *
 * 管理行程事件的 CRUD、视图切换、日期导航与编辑弹窗状态。
 * 通过 REST API 与后端 ScheduleStore 交互。
 */
import { create } from 'zustand'
import { subscribePanelEvent } from '@/hooks/usePanelBus'
import dayjs from 'dayjs'
import isoWeek from 'dayjs/plugin/isoWeek'
import isBetween from 'dayjs/plugin/isBetween'

dayjs.extend(isoWeek)
dayjs.extend(isBetween)

// ── 类型定义 ──

export type CalendarView = 'month' | 'week' | 'day' | 'agenda'

export type EventCategory = 'work' | 'personal' | 'important' | 'other'

export interface CalEvent {
  id: string
  title: string
  description: string
  start_time: string
  end_time: string | null
  all_day: number  // 0 | 1
  location: string
  category: string
  color: string | null
  recurrence: string | null
  created_at: string
  updated_at: string
}

export interface EventFormData {
  title: string
  start_time: string
  end_time?: string
  all_day?: boolean
  description?: string
  location?: string
  category?: EventCategory
  color?: string
}

// ── 常量 ──

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

/** 分类颜色映射 */
export const CATEGORY_COLORS: Record<string, string> = {
  work: 'var(--event-work, #3b82f6)',
  personal: 'var(--event-personal, #22c55e)',
  important: 'var(--event-important, #ef4444)',
  other: 'var(--event-other, #a78bfa)',
}

export const CATEGORY_LABELS: Record<string, string> = {
  work: '工作',
  personal: '个人',
  important: '重要',
  other: '其他',
}

// ── Store 接口 ──

interface CalendarState {
  events: CalEvent[]
  loading: boolean
  error: string | null
  currentView: CalendarView
  currentDate: dayjs.Dayjs
  selectedEventId: string | null
  showEditor: boolean
  searchKeyword: string
  searchResults: CalEvent[] | null

  // actions
  loadEvents: (start?: string, end?: string) => Promise<void>
  addEvent: (data: EventFormData) => Promise<CalEvent | null>
  updateEvent: (id: string, data: Partial<EventFormData>) => Promise<boolean>
  deleteEvent: (id: string) => Promise<boolean>
  searchEvents: (keyword: string) => Promise<void>
  clearSearch: () => void

  setView: (view: CalendarView) => void
  navigateDate: (delta: number) => void
  goToday: () => void
  setDate: (date: dayjs.Dayjs) => void

  openEditor: (eventId?: string) => void
  closeEditor: () => void
  clearError: () => void
}

// ── 辅助函数 ──

/** 根据当前视图计算查询范围（含余量） */
function computeRange(view: CalendarView, date: dayjs.Dayjs): { start: string; end: string } {
  if (view === 'month') {
    // 月视图：当月第一天往前推一周（覆盖上月末尾显示的格子），往后推一周
    const monthStart = date.startOf('month')
    const start = monthStart.subtract(7, 'day')
    const end = date.endOf('month').add(7, 'day')
    return { start: start.format('YYYY-MM-DDTHH:mm:ss'), end: end.format('YYYY-MM-DDTHH:mm:ss') }
  }
  if (view === 'week') {
    const start = date.startOf('week')
    const end = date.endOf('week').add(1, 'day')
    return { start: start.format('YYYY-MM-DDTHH:mm:ss'), end: end.format('YYYY-MM-DDTHH:mm:ss') }
  }
  if (view === 'day') {
    const start = date.startOf('day')
    const end = date.endOf('day')
    return { start: start.format('YYYY-MM-DDTHH:mm:ss'), end: end.format('YYYY-MM-DDTHH:mm:ss') }
  }
  // agenda：查询未来 30 天
  const start = dayjs().startOf('day')
  const end = start.add(30, 'day')
  return { start: start.format('YYYY-MM-DDTHH:mm:ss'), end: end.format('YYYY-MM-DDTHH:mm:ss') }
}

// ── Store 创建 ──

export const useCalendarStore = create<CalendarState>((set, get) => ({
  events: [],
  loading: false,
  error: null,
  currentView: 'month',
  currentDate: dayjs(),
  selectedEventId: null,
  showEditor: false,
  searchKeyword: '',
  searchResults: null,

  loadEvents: async (start?, end?) => {
    const { currentView, currentDate } = get()
    const range = (start && end) ? { start, end } : computeRange(currentView, currentDate)
    set({ loading: true, error: null })
    try {
      const params = new URLSearchParams({ start: range.start, end: range.end })
      const resp = await fetch(`${API_BASE}/api/calendar/events?${params}`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      if (data.success) {
        set({ events: data.events as CalEvent[], loading: false })
      } else {
        set({ error: data.detail || '加载失败', loading: false })
      }
    } catch (e) {
      set({ error: (e as Error).message, loading: false })
    }
  },

  addEvent: async (data: EventFormData) => {
    set({ error: null })
    try {
      const resp = await fetch(`${API_BASE}/api/calendar/events`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const result = await resp.json()
      if (result.success) {
        // 重新加载当前范围
        await get().loadEvents()
        return result.event as CalEvent
      }
      throw new Error(result.detail || '添加失败')
    } catch (e) {
      set({ error: (e as Error).message })
      return null
    }
  },

  updateEvent: async (id: string, data: Partial<EventFormData>) => {
    set({ error: null })
    try {
      const resp = await fetch(`${API_BASE}/api/calendar/events/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const result = await resp.json()
      if (result.success) {
        await get().loadEvents()
        return true
      }
      throw new Error(result.detail || '更新失败')
    } catch (e) {
      set({ error: (e as Error).message })
      return false
    }
  },

  deleteEvent: async (id: string) => {
    set({ error: null })
    try {
      const resp = await fetch(`${API_BASE}/api/calendar/events/${id}`, { method: 'DELETE' })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const result = await resp.json()
      if (result.success) {
        await get().loadEvents()
        return true
      }
      throw new Error(result.detail || '删除失败')
    } catch (e) {
      set({ error: (e as Error).message })
      return false
    }
  },

  searchEvents: async (keyword: string) => {
    if (!keyword.trim()) {
      set({ searchResults: null, searchKeyword: '' })
      return
    }
    set({ searchKeyword: keyword, loading: true, error: null })
    try {
      const resp = await fetch(`${API_BASE}/api/calendar/search?q=${encodeURIComponent(keyword)}`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      if (data.success) {
        set({ searchResults: data.events as CalEvent[], loading: false })
      } else {
        set({ error: data.detail || '搜索失败', loading: false })
      }
    } catch (e) {
      set({ error: (e as Error).message, loading: false })
    }
  },

  clearSearch: () => set({ searchResults: null, searchKeyword: '' }),

  setView: (view: CalendarView) => {
    set({ currentView: view })
    // 视图切换后重新加载对应范围的事件
    get().loadEvents()
  },

  navigateDate: (delta: number) => {
    const { currentView, currentDate } = get()
    let newDate: dayjs.Dayjs
    if (currentView === 'month') {
      newDate = currentDate.add(delta, 'month')
    } else if (currentView === 'week') {
      newDate = currentDate.add(delta, 'week')
    } else if (currentView === 'day') {
      newDate = currentDate.add(delta, 'day')
    } else {
      // agenda 不分页，直接翻月
      newDate = currentDate.add(delta, 'month')
    }
    set({ currentDate: newDate })
    get().loadEvents()
  },

  goToday: () => {
    set({ currentDate: dayjs() })
    get().loadEvents()
  },

  setDate: (date: dayjs.Dayjs) => {
    set({ currentDate: date })
    get().loadEvents()
  },

  openEditor: (eventId?: string) => {
    set({ showEditor: true, selectedEventId: eventId || null })
  },

  closeEditor: () => {
    set({ showEditor: false, selectedEventId: null })
  },

  clearError: () => set({ error: null }),
}))

// ── PanelBus 订阅：Agent 工具操作行程后自动刷新 ──

subscribePanelEvent('calendar', () => {
  // 收到 calendar 面板更新事件时，重新加载当前范围
  const store = useCalendarStore.getState()
  if (store.events.length >= 0) {
    store.loadEvents()
  }
})

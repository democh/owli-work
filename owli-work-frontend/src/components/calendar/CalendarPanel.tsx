/**
 * 日历面板容器
 *
 * 顶部工具栏（视图切换/导航/新建）+ 中间内容区（按 currentView 渲染）+ 底部图例。
 */
import { useEffect } from 'react'
import { ChevronLeft, ChevronRight, Plus, Search, X } from 'lucide-react'
import { useCalendarStore, CATEGORY_COLORS, CATEGORY_LABELS } from '@/stores/calendarStore'
import { MonthView } from './MonthView'
import { WeekView } from './WeekView'
import { DayView } from './DayView'
import { AgendaView } from './AgendaView'
import { EventEditor } from './EventEditor'
import { useState } from 'react'
import type { CalendarView } from '@/stores/calendarStore'

const VIEW_OPTIONS: { id: CalendarView; label: string }[] = [
  { id: 'month', label: '月' },
  { id: 'week', label: '周' },
  { id: 'day', label: '日' },
  { id: 'agenda', label: '议程' },
]

export function CalendarPanel() {
  const currentView = useCalendarStore((s) => s.currentView)
  const currentDate = useCalendarStore((s) => s.currentDate)
  const loading = useCalendarStore((s) => s.loading)
  const error = useCalendarStore((s) => s.error)
  const showEditor = useCalendarStore((s) => s.showEditor)
  const loadEvents = useCalendarStore((s) => s.loadEvents)
  const setView = useCalendarStore((s) => s.setView)
  const navigateDate = useCalendarStore((s) => s.navigateDate)
  const goToday = useCalendarStore((s) => s.goToday)
  const openEditor = useCalendarStore((s) => s.openEditor)
  const clearError = useCalendarStore((s) => s.clearError)
  const searchEvents = useCalendarStore((s) => s.searchEvents)
  const clearSearch = useCalendarStore((s) => s.clearSearch)
  const searchResults = useCalendarStore((s) => s.searchResults)

  const [searchInput, setSearchInput] = useState('')
  const [showSearch, setShowSearch] = useState(false)

  // 首次挂载加载事件
  useEffect(() => {
    loadEvents()
  }, [loadEvents])

  // 标题文案
  const titleText = (() => {
    if (currentView === 'month') return currentDate.format('YYYY年 M月')
    if (currentView === 'week') {
      const s = currentDate.startOf('week')
      const e = currentDate.endOf('week')
      return s.format('M月D日') + ' - ' + e.format('M月D日')
    }
    if (currentView === 'day') return currentDate.format('YYYY年M月D日 dddd')
    return '近期议程'
  })()

  const handleSearch = () => {
    if (searchInput.trim()) {
      searchEvents(searchInput)
    } else {
      clearSearch()
    }
  }

  return (
    <div className="calendar-panel">
      {/* 工具栏 */}
      <div className="calendar-toolbar">
        <div className="calendar-toolbar-left">
          <button className="calendar-nav-btn" onClick={() => navigateDate(-1)} title="上一个">
            <ChevronLeft size={16} />
          </button>
          <button className="calendar-today-btn" onClick={goToday}>今天</button>
          <button className="calendar-nav-btn" onClick={() => navigateDate(1)} title="下一个">
            <ChevronRight size={16} />
          </button>
          <span className="calendar-title">{titleText}</span>
        </div>
        <div className="calendar-toolbar-right">
          <div className="calendar-view-switcher">
            {VIEW_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                className={`calendar-view-btn ${currentView === opt.id ? 'active' : ''}`}
                onClick={() => setView(opt.id)}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <button
            className="calendar-icon-btn"
            onClick={() => setShowSearch(!showSearch)}
            title="搜索行程"
          >
            <Search size={15} />
          </button>
          <button className="calendar-new-btn" onClick={() => openEditor()} title="新建行程">
            <Plus size={15} />
            <span>新建</span>
          </button>
        </div>
      </div>

      {/* 搜索栏 */}
      {showSearch && (
        <div className="calendar-search-bar">
          <input
            type="text"
            className="calendar-search-input"
            placeholder="搜索行程标题或描述..."
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
            autoFocus
          />
          <button className="calendar-search-go" onClick={handleSearch}>搜索</button>
          {searchResults !== null && (
            <button
              className="calendar-search-clear"
              onClick={() => { clearSearch(); setSearchInput('') }}
            >
              <X size={14} /> 清除
            </button>
          )}
        </div>
      )}

      {/* 错误提示 */}
      {error && (
        <div className="calendar-error-bar">
          <span>{error}</span>
          <button onClick={clearError} title="关闭"><X size={12} /></button>
        </div>
      )}

      {/* 内容区 */}
      <div className="calendar-content">
        {loading && <div className="calendar-loading">加载中...</div>}
        {searchResults !== null ? (
          <AgendaView events={searchResults} isSearchResult />
        ) : (
          <>
            {currentView === 'month' && <MonthView />}
            {currentView === 'week' && <WeekView />}
            {currentView === 'day' && <DayView />}
            {currentView === 'agenda' && <AgendaView />}
          </>
        )}
      </div>

      {/* 底部图例 */}
      <div className="calendar-legend">
        {Object.entries(CATEGORY_COLORS).map(([key, color]) => (
          <span key={key} className="calendar-legend-item">
            <span className="calendar-legend-dot" style={{ background: color }} />
            {CATEGORY_LABELS[key]}
          </span>
        ))}
      </div>

      {/* 编辑弹窗 */}
      {showEditor && <EventEditor />}
    </div>
  )
}

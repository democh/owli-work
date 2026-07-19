/**
 * 月视图：7列×6行日期网格
 *
 * 每格显示日期数字 + 当日行程色块（最多3条，超出显示 +N）。
 */
import { useMemo } from 'react'
import dayjs from 'dayjs'
import { useCalendarStore, CATEGORY_COLORS } from '@/stores/calendarStore'
import type { CalEvent } from '@/stores/calendarStore'

const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六']
const MAX_VISIBLE = 3

/** 获取月视图的42格日期数组 */
function getMonthDays(date: dayjs.Dayjs): dayjs.Dayjs[] {
  const monthStart = date.startOf('month')
  const gridStart = monthStart.startOf('week')  // 周日开头
  return Array.from({ length: 42 }, (_, i) => gridStart.add(i, 'day'))
}

/** 判断事件是否在某天 */
function isEventOnDay(ev: CalEvent, day: dayjs.Dayjs): boolean {
  const evStart = dayjs(ev.start_time)
  const evEnd = ev.end_time ? dayjs(ev.end_time) : evStart
  const dayStart = day.startOf('day')
  const dayEnd = day.endOf('day')
  // 事件跨越当天即匹配
  return evStart.isBefore(dayEnd) && evEnd.isAfter(dayStart) || evStart.isSame(day, 'day')
}

export function MonthView() {
  const currentDate = useCalendarStore((s) => s.currentDate)
  const events = useCalendarStore((s) => s.events)
  const setDate = useCalendarStore((s) => s.setDate)
  const setView = useCalendarStore((s) => s.setView)
  const openEditor = useCalendarStore((s) => s.openEditor)

  const days = useMemo(() => getMonthDays(currentDate), [currentDate])
  const today = dayjs()

  const handleClickDay = (day: dayjs.Dayjs) => {
    setDate(day)
    setView('day')
  }

  const handleClickEvent = (e: React.MouseEvent, eventId: string) => {
    e.stopPropagation()
    openEditor(eventId)
  }

  return (
    <div className="month-view">
      <div className="month-weekday-header">
        {WEEKDAYS.map((wd) => (
          <div key={wd} className="month-weekday-cell">{wd}</div>
        ))}
      </div>
      <div className="month-grid">
        {days.map((day, i) => {
          const isCurrentMonth = day.month() === currentDate.month()
          const isToday = day.isSame(today, 'day')
          const dayEvents = events.filter((ev) => isEventOnDay(ev, day))
          const visible = dayEvents.slice(0, MAX_VISIBLE)
          const remaining = dayEvents.length - MAX_VISIBLE

          return (
            <div
              key={i}
              className={`month-cell ${!isCurrentMonth ? 'other-month' : ''} ${isToday ? 'today' : ''}`}
              onClick={() => handleClickDay(day)}
            >
              <div className="month-cell-date">
                <span className={isToday ? 'month-cell-today-num' : ''}>{day.date()}</span>
              </div>
              <div className="month-cell-events">
                {visible.map((ev) => (
                  <div
                    key={ev.id}
                    className="month-event-chip"
                    style={{ borderLeftColor: ev.color || CATEGORY_COLORS[ev.category] || CATEGORY_COLORS.other }}
                    onClick={(e) => handleClickEvent(e, ev.id)}
                    title={`${ev.title} ${dayjs(ev.start_time).format('HH:mm')}`}
                  >
                    <span className="month-event-time">
                      {ev.all_day ? '全天' : dayjs(ev.start_time).format('HH:mm')}
                    </span>
                    <span className="month-event-title">{ev.title}</span>
                  </div>
                ))}
                {remaining > 0 && (
                  <div className="month-event-more">+{remaining} 更多</div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

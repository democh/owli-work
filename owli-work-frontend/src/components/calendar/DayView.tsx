/**
 * 日视图：单日时间轴
 *
 * 左侧小时刻度，右侧行程卡片。
 */
import dayjs from 'dayjs'
import { useCalendarStore, CATEGORY_COLORS } from '@/stores/calendarStore'

const HOURS = Array.from({ length: 24 }, (_, i) => i)
const HOUR_HEIGHT = 56  // px per hour

export function DayView() {
  const currentDate = useCalendarStore((s) => s.currentDate)
  const events = useCalendarStore((s) => s.events)
  const openEditor = useCalendarStore((s) => s.openEditor)
  const today = dayjs()
  const isToday = currentDate.isSame(today, 'day')

  const dayEvents = events.filter((ev) => {
    const evStart = dayjs(ev.start_time)
    const evEnd = ev.end_time ? dayjs(ev.end_time) : evStart
    return evStart.isBefore(currentDate.endOf('day')) && evEnd.isAfter(currentDate.startOf('day'))
  })

  // 全天事件
  const allDayEvents = dayEvents.filter((ev) => ev.all_day)
  const timedEvents = dayEvents.filter((ev) => !ev.all_day)

  const handleEventClick = (e: React.MouseEvent, eventId: string) => {
    e.stopPropagation()
    openEditor(eventId)
  }

  return (
    <div className="day-view">
      {/* 全天事件区 */}
      {allDayEvents.length > 0 && (
        <div className="day-all-day-section">
          <span className="day-all-day-label">全天</span>
          <div className="day-all-day-events">
            {allDayEvents.map((ev) => (
              <div
                key={ev.id}
                className="day-all-day-chip"
                style={{ borderLeftColor: ev.color || CATEGORY_COLORS[ev.category] || CATEGORY_COLORS.other }}
                onClick={(e) => handleEventClick(e, ev.id)}
              >
                {ev.title}
              </div>
            ))}
          </div>
        </div>
      )}
      {/* 时间轴 */}
      <div className="day-body">
        <div className="day-time-axis">
          {HOURS.map((h) => (
            <div key={h} className="day-time-label" style={{ height: HOUR_HEIGHT }}>
              {h === 0 ? '' : `${String(h).padStart(2, '0')}:00`}
            </div>
          ))}
        </div>
        <div className="day-event-area">
          {/* 当前时间线 */}
          {isToday && (
            <div
              className="day-now-line"
              style={{ top: (today.hour() * 60 + today.minute()) / 60 * HOUR_HEIGHT }}
            >
              <span className="day-now-dot" />
            </div>
          )}
          {HOURS.map((h) => (
            <div key={h} className="day-hour-slot" style={{ height: HOUR_HEIGHT }} />
          ))}
          {timedEvents.map((ev) => {
            const evStart = dayjs(ev.start_time)
            const evEnd = ev.end_time ? dayjs(ev.end_time) : evStart.add(1, 'hour')
            const dayStart = currentDate.startOf('day')
            const startMin = Math.max(0, evStart.diff(dayStart, 'minute'))
            const endMin = Math.min(24 * 60, evEnd.diff(dayStart, 'minute'))
            const top = (startMin / 60) * HOUR_HEIGHT
            const height = Math.max(28, ((endMin - startMin) / 60) * HOUR_HEIGHT)
            const color = ev.color || CATEGORY_COLORS[ev.category] || CATEGORY_COLORS.other

            return (
              <div
                key={ev.id}
                className="day-event-card"
                style={{ top, height, borderLeftColor: color }}
                onClick={(e) => handleEventClick(e, ev.id)}
              >
                <div className="day-event-time">
                  {evStart.format('HH:mm')}
                  {ev.end_time ? ' - ' + evEnd.format('HH:mm') : ''}
                </div>
                <div className="day-event-title">{ev.title}</div>
                {ev.location && <div className="day-event-loc">{ev.location}</div>}
                {ev.description && <div className="day-event-desc">{ev.description}</div>}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

/**
 * 周视图：7列日期 + 左侧时间轴
 *
 * 行程按时间跨度渲染为色块，点击空白时段快速创建。
 */
import { useMemo, useRef } from 'react'
import dayjs from 'dayjs'
import { useCalendarStore, CATEGORY_COLORS } from '@/stores/calendarStore'
import type { CalEvent } from '@/stores/calendarStore'

const HOURS = Array.from({ length: 24 }, (_, i) => i)
const HOUR_HEIGHT = 48  // px per hour

const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六']

/** 获取事件在当天时间轴上的 top 和 height */
function getEventLayout(ev: CalEvent, day: dayjs.Dayjs) {
  const evStart = dayjs(ev.start_time)
  const evEnd = ev.end_time ? dayjs(ev.end_time) : evStart.add(1, 'hour')
  const dayStart = day.startOf('day')

  const startMin = Math.max(0, evStart.diff(dayStart, 'minute'))
  const endMin = Math.min(24 * 60, evEnd.diff(dayStart, 'minute'))
  // 事件可能从前一天开始
  if (evStart.isBefore(dayStart)) {
    // 跨天事件从 00:00 开始
  }
  const top = (startMin / 60) * HOUR_HEIGHT
  const height = Math.max(20, ((endMin - startMin) / 60) * HOUR_HEIGHT)
  return { top, height }
}

export function WeekView() {
  const currentDate = useCalendarStore((s) => s.currentDate)
  const events = useCalendarStore((s) => s.events)
  const openEditor = useCalendarStore((s) => s.openEditor)
  const scrollRef = useRef<HTMLDivElement>(null)

  const weekDays = useMemo(() => {
    const start = currentDate.startOf('week')
    return Array.from({ length: 7 }, (_, i) => start.add(i, 'day'))
  }, [currentDate])

  const today = dayjs()

  const handleEventClick = (e: React.MouseEvent, eventId: string) => {
    e.stopPropagation()
    openEditor(eventId)
  }

  const handleSlotClick = (day: dayjs.Dayjs, hour: number) => {
    // 快速创建：在该时段创建新事件
    const start = day.hour(hour).minute(0).second(0)
    useCalendarStore.setState({
      showEditor: true,
      selectedEventId: null,
    })
    // 通过临时状态传递默认时间
    sessionStorage.setItem('calendar_quick_start', start.format('YYYY-MM-DDTHH:mm:ss'))
  }

  return (
    <div className="week-view" ref={scrollRef}>
      {/* 日期表头 */}
      <div className="week-header">
        <div className="week-header-time-col" />
        {weekDays.map((day) => {
          const isToday = day.isSame(today, 'day')
          return (
            <div key={day.format()} className={`week-header-day ${isToday ? 'today' : ''}`}>
              <span className="week-header-wd">{WEEKDAYS[day.day()]}</span>
              <span className={`week-header-date ${isToday ? 'today-num' : ''}`}>{day.date()}</span>
            </div>
          )
        })}
      </div>
      {/* 时间轴 */}
      <div className="week-body">
        {/* 左侧小时刻度 */}
        <div className="week-time-axis">
          {HOURS.map((h) => (
            <div key={h} className="week-time-label" style={{ height: HOUR_HEIGHT }}>
              {h === 0 ? '' : `${String(h).padStart(2, '0')}:00`}
            </div>
          ))}
        </div>
        {/* 7列日期 */}
        {weekDays.map((day) => {
          const dayEvents = events.filter((ev) => {
            const evStart = dayjs(ev.start_time)
            const evEnd = ev.end_time ? dayjs(ev.end_time) : evStart
            return evStart.isBefore(day.endOf('day')) && evEnd.isAfter(day.startOf('day'))
          })
          return (
            <div key={day.format()} className="week-day-col">
              {HOURS.map((h) => (
                <div
                  key={h}
                  className="week-hour-slot"
                  style={{ height: HOUR_HEIGHT }}
                  onClick={() => handleSlotClick(day, h)}
                />
              ))}
              {dayEvents.map((ev) => {
                const { top, height } = getEventLayout(ev, day)
                const color = ev.color || CATEGORY_COLORS[ev.category] || CATEGORY_COLORS.other
                return (
                  <div
                    key={ev.id}
                    className="week-event-block"
                    style={{ top, height, borderLeftColor: color }}
                    onClick={(e) => handleEventClick(e, ev.id)}
                  >
                    <div className="week-event-time">
                      {ev.all_day ? '全天' : dayjs(ev.start_time).format('HH:mm')}
                      {ev.end_time && !ev.all_day ? '-' + dayjs(ev.end_time).format('HH:mm') : ''}
                    </div>
                    <div className="week-event-title">{ev.title}</div>
                    {ev.location && <div className="week-event-loc">{ev.location}</div>}
                  </div>
                )
              })}
            </div>
          )
        })}
      </div>
    </div>
  )
}

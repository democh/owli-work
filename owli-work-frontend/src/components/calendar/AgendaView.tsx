/**
 * 议程列表视图
 *
 * 按日期分组的时间线列表，适合快速浏览近期安排。
 * 支持作为搜索结果展示。
 */
import { useMemo, useState } from 'react'
import dayjs from 'dayjs'
import { MapPin, Clock, Trash2 } from 'lucide-react'
import { useCalendarStore, CATEGORY_COLORS, CATEGORY_LABELS } from '@/stores/calendarStore'
import type { CalEvent } from '@/stores/calendarStore'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'

interface AgendaViewProps {
  events?: CalEvent[]
  isSearchResult?: boolean
}

export function AgendaView({ events: propEvents, isSearchResult }: AgendaViewProps) {
  const storeEvents = useCalendarStore((s) => s.events)
  const openEditor = useCalendarStore((s) => s.openEditor)
  const deleteEvent = useCalendarStore((s) => s.deleteEvent)
  const events = propEvents ?? storeEvents
  const [deleteTargetId, setDeleteTargetId] = useState<string | null>(null)

  // 按日期分组
  const grouped = useMemo(() => {
    const map = new Map<string, CalEvent[]>()
    const sorted = [...events].sort((a, b) =>
      dayjs(a.start_time).valueOf() - dayjs(b.start_time).valueOf()
    )
    for (const ev of sorted) {
      const dateKey = dayjs(ev.start_time).format('YYYY-MM-DD')
      if (!map.has(dateKey)) map.set(dateKey, [])
      map.get(dateKey)!.push(ev)
    }
    return Array.from(map.entries())
  }, [events])

  if (events.length === 0) {
    return (
      <div className="agenda-empty">
        <p>{isSearchResult ? '未找到匹配的行程' : '暂无行程安排'}</p>
      </div>
    )
  }

  const handleDelete = async () => {
    if (deleteTargetId) {
      await deleteEvent(deleteTargetId)
      setDeleteTargetId(null)
    }
  }

  return (
    <>
    <div className="agenda-view">
      {grouped.map(([dateKey, dayEvents]) => {
        const day = dayjs(dateKey)
        const isToday = day.isSame(dayjs(), 'day')
        return (
          <div key={dateKey} className="agenda-date-group">
            <div className="agenda-date-header">
              <span className={`agenda-date-num ${isToday ? 'today' : ''}`}>{day.date()}</span>
              <div className="agenda-date-info">
                <span className="agenda-date-month">{day.format('M月')}</span>
                <span className="agenda-date-wd">{isToday ? '今天' : day.format('dddd')}</span>
              </div>
            </div>
            <div className="agenda-items">
              {dayEvents.map((ev) => {
                const color = ev.color || CATEGORY_COLORS[ev.category] || CATEGORY_COLORS.other
                return (
                  <div
                    key={ev.id}
                    className="agenda-item"
                    style={{ borderLeftColor: color }}
                    onClick={() => openEditor(ev.id)}
                  >
                    <div className="agenda-item-time">
                      <Clock size={12} />
                      {ev.all_day ? '全天' : dayjs(ev.start_time).format('HH:mm')}
                      {ev.end_time && !ev.all_day ? '-' + dayjs(ev.end_time).format('HH:mm') : ''}
                    </div>
                    <div className="agenda-item-main">
                      <div className="agenda-item-title">{ev.title}</div>
                      {ev.description && <div className="agenda-item-desc">{ev.description}</div>}
                      <div className="agenda-item-meta">
                        {ev.location && (
                          <span className="agenda-item-loc">
                            <MapPin size={11} /> {ev.location}
                          </span>
                        )}
                        <span className="agenda-item-cat" style={{ color }}>
                          {CATEGORY_LABELS[ev.category] || ev.category}
                        </span>
                      </div>
                    </div>
                    <button
                      className="agenda-item-del"
                      onClick={(e) => { e.stopPropagation(); setDeleteTargetId(ev.id) }}
                      title="删除"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
    <ConfirmDialog
      open={!!deleteTargetId}
      message="删除后无法恢复，确定要删除此行程吗？"
      onConfirm={handleDelete}
      onCancel={() => setDeleteTargetId(null)}
    />
    </>
  )
}

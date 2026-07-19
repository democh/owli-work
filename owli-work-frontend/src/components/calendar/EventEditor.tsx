/**
 * 行程编辑弹窗
 *
 * 新建/编辑双模式，支持全天开关、起止时间、地点、分类、描述。
 */
import { useState, useEffect } from 'react'
import { X, Trash2 } from 'lucide-react'
import dayjs from 'dayjs'
import {
  useCalendarStore,
  CATEGORY_COLORS,
  CATEGORY_LABELS,
} from '@/stores/calendarStore'
import type { EventCategory, EventFormData } from '@/stores/calendarStore'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'

const CATEGORY_OPTIONS: EventCategory[] = ['work', 'personal', 'important', 'other']

export function EventEditor() {
  const selectedEventId = useCalendarStore((s) => s.selectedEventId)
  const events = useCalendarStore((s) => s.events)
  const closeEditor = useCalendarStore((s) => s.closeEditor)
  const addEvent = useCalendarStore((s) => s.addEvent)
  const updateEvent = useCalendarStore((s) => s.updateEvent)
  const deleteEvent = useCalendarStore((s) => s.deleteEvent)

  const isEdit = !!selectedEventId
  const existing = isEdit ? events.find((e) => e.id === selectedEventId) : null

  // 表单状态
  const [title, setTitle] = useState(existing?.title || '')
  const [allDay, setAllDay] = useState(existing ? !!existing.all_day : false)
  const [startTime, setStartTime] = useState(
    existing?.start_time
      ? dayjs(existing.start_time).format('YYYY-MM-DDTHH:mm')
      : sessionStorage.getItem('calendar_quick_start')
        ? dayjs(sessionStorage.getItem('calendar_quick_start')).format('YYYY-MM-DDTHH:mm')
        : dayjs().add(1, 'hour').minute(0).format('YYYY-MM-DDTHH:mm')
  )
  const [endTime, setEndTime] = useState(
    existing?.end_time
      ? dayjs(existing.end_time).format('YYYY-MM-DDTHH:mm')
      : ''
  )
  const [location, setLocation] = useState(existing?.location || '')
  const [category, setCategory] = useState<EventCategory>(
    (existing?.category as EventCategory) || 'other'
  )
  const [description, setDescription] = useState(existing?.description || '')
  const [saving, setSaving] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  // 清理 quick_start
  useEffect(() => {
    return () => sessionStorage.removeItem('calendar_quick_start')
  }, [])

  const handleSave = async () => {
    if (!title.trim()) return
    setSaving(true)

    const data: EventFormData = {
      title: title.trim(),
      start_time: dayjs(startTime).format('YYYY-MM-DDTHH:mm:ss'),
      end_time: endTime ? dayjs(endTime).format('YYYY-MM-DDTHH:mm:ss') : undefined,
      all_day: allDay,
      location: location.trim() || undefined,
      category,
      description: description.trim() || undefined,
    }

    if (isEdit && selectedEventId) {
      await updateEvent(selectedEventId, data)
    } else {
      await addEvent(data)
    }
    setSaving(false)
    closeEditor()
  }

  const handleDelete = async () => {
    if (!selectedEventId) return
    await deleteEvent(selectedEventId)
    setShowDeleteConfirm(false)
    closeEditor()
  }

  const handleBackdropClick = (e: React.MouseEvent) => {
    if (e.target === e.currentTarget) closeEditor()
  }

  return (
    <div className="event-editor-overlay" onClick={handleBackdropClick}>
      <div className="event-editor">
        <div className="event-editor-header">
          <span className="event-editor-title">{isEdit ? '编辑行程' : '新建行程'}</span>
          <button className="event-editor-close" onClick={closeEditor} title="关闭">
            <X size={16} />
          </button>
        </div>

        <div className="event-editor-body">
          {/* 标题 */}
          <div className="event-editor-field">
            <label>标题</label>
            <input
              type="text"
              className="event-editor-input"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="行程标题"
              autoFocus
              onKeyDown={(e) => e.key === 'Enter' && handleSave()}
            />
          </div>

          {/* 全天开关 */}
          <div className="event-editor-field-row">
            <label>全天事件</label>
            <button
              className={`event-editor-switch ${allDay ? 'on' : ''}`}
              onClick={() => setAllDay(!allDay)}
            >
              <span className="event-editor-switch-thumb" />
            </button>
          </div>

          {/* 时间 */}
          <div className="event-editor-field-row">
            <div className="event-editor-field">
              <label>开始{allDay ? '日期' : '时间'}</label>
              <input
                type={allDay ? 'date' : 'datetime-local'}
                className="event-editor-input"
                value={allDay ? startTime.slice(0, 10) : startTime}
                onChange={(e) => setStartTime(e.target.value)}
              />
            </div>
            <div className="event-editor-field">
              <label>结束{allDay ? '日期' : '时间'}</label>
              <input
                type={allDay ? 'date' : 'datetime-local'}
                className="event-editor-input"
                value={endTime ? (allDay ? endTime.slice(0, 10) : endTime) : ''}
                onChange={(e) => setEndTime(e.target.value)}
              />
            </div>
          </div>

          {/* 地点 */}
          <div className="event-editor-field">
            <label>地点</label>
            <input
              type="text"
              className="event-editor-input"
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder="行程地点（可选）"
            />
          </div>

          {/* 分类 */}
          <div className="event-editor-field">
            <label>分类</label>
            <div className="event-editor-category-row">
              {CATEGORY_OPTIONS.map((cat) => (
                <button
                  key={cat}
                  className={`event-editor-cat-btn ${category === cat ? 'active' : ''}`}
                  style={category === cat ? { borderColor: CATEGORY_COLORS[cat] } : {}}
                  onClick={() => setCategory(cat)}
                >
                  <span className="event-editor-cat-dot" style={{ background: CATEGORY_COLORS[cat] }} />
                  {CATEGORY_LABELS[cat]}
                </button>
              ))}
            </div>
          </div>

          {/* 描述 */}
          <div className="event-editor-field">
            <label>描述</label>
            <textarea
              className="event-editor-textarea"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="行程描述（可选）"
              rows={3}
            />
          </div>
        </div>

        <div className="event-editor-footer">
          {isEdit && (
            <button className="event-editor-del-btn" onClick={() => setShowDeleteConfirm(true)} title="删除">
              <Trash2 size={14} /> 删除
            </button>
          )}
          <div className="event-editor-footer-right">
            <button className="event-editor-cancel-btn" onClick={closeEditor}>取消</button>
            <button
              className="event-editor-save-btn"
              onClick={handleSave}
              disabled={!title.trim() || saving}
            >
              {saving ? '保存中...' : '保存'}
            </button>
          </div>
        </div>
      </div>
      <ConfirmDialog
        open={showDeleteConfirm}
        message="删除后无法恢复，确定要删除此行程吗？"
        onConfirm={handleDelete}
        onCancel={() => setShowDeleteConfirm(false)}
      />
    </div>
  )
}

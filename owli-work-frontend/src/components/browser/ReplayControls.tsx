import { useState, useEffect } from 'react'
import { Play, Pause, Square, RefreshCw, Trash2 } from 'lucide-react'
import type { RecordingSummary } from '@/stores/browserStore'

interface ReplayControlsProps {
  recordings: RecordingSummary[]
  replaying: boolean
  progress: { current: number; total: number }
  onStartReplay: (recordingId: string, speed?: number) => void
  onPauseReplay: () => void
  onResumeReplay: () => void
  onStopReplay: () => void
  onSetSpeed: (speed: number) => void
  onListRecordings: () => void
  onDeleteRecording: (recordingId: string) => void
}

const SPEED_OPTIONS = [0.5, 1, 1.5, 2]

export function ReplayControls({
  recordings,
  replaying,
  progress,
  onStartReplay,
  onPauseReplay,
  onResumeReplay,
  onStopReplay,
  onSetSpeed,
  onListRecordings,
  onDeleteRecording,
}: ReplayControlsProps) {
  const [speed, setSpeed] = useState(1)
  const [selectedId, setSelectedId] = useState('')
  const [paused, setPaused] = useState(false)

  useEffect(() => {
    onListRecordings()
  }, [])

  // 删除的录制已不在列表中，清空选中
  useEffect(() => {
    if (selectedId && !recordings.some(r => r.id === selectedId)) {
      setSelectedId('')
    }
  }, [recordings, selectedId])

  const handleSpeedChange = (newSpeed: number) => {
    setSpeed(newSpeed)
    onSetSpeed(newSpeed)
  }

  const handlePlay = () => {
    if (replaying && paused) {
      onResumeReplay()
      setPaused(false)
    } else if (!replaying && selectedId) {
      onStartReplay(selectedId, speed)
      setPaused(false)
    }
  }

  const handlePause = () => {
    onPauseReplay()
    setPaused(true)
  }

  const handleStop = () => {
    onStopReplay()
    setPaused(false)
  }

  const progressPct = progress.total > 0
    ? Math.round((progress.current / progress.total) * 100)
    : 0

  return (
    <div className="replay-controls">
      {/* 录制列表 */}
      <div className="replay-recordings">
        <div className="replay-recordings-header">
          <span>录制列表</span>
          <button className="replay-refresh-btn" onClick={onListRecordings} title="刷新">
            <RefreshCw size={12} />
          </button>
        </div>
        {recordings.length === 0 ? (
          <p className="replay-empty">暂无录制记录</p>
        ) : (
          <div className="replay-list">
            {recordings.map((r) => (
              <label
                key={r.id}
                className={`replay-item ${selectedId === r.id ? 'selected' : ''}`}
              >
                <input
                  type="radio"
                  name="recording"
                  value={r.id}
                  checked={selectedId === r.id}
                  onChange={() => setSelectedId(r.id)}
                  disabled={replaying}
                />
                <div className="replay-item-info">
                  <span className="replay-item-name">{r.name}</span>
                  <span className="replay-item-meta">
                    {r.action_count} 步 / {r.duration.toFixed(1)}s
                  </span>
                </div>
                <button
                  className="replay-delete-btn"
                  onClick={(e) => {
                    e.preventDefault()
                    e.stopPropagation()
                    onDeleteRecording(r.id)
                  }}
                  disabled={replaying}
                  title="删除录制"
                >
                  <Trash2 size={12} />
                </button>
              </label>
            ))}
          </div>
        )}
      </div>

      {/* 播放控制 */}
      <div className="replay-playback">
        {/* 进度条 */}
        {replaying && (
          <div className="replay-progress">
            <div className="replay-progress-bar">
              <div className="replay-progress-fill" style={{ width: `${progressPct}%` }} />
            </div>
            <span className="replay-progress-text">
              {progress.current}/{progress.total}
            </span>
          </div>
        )}

        {/* 按钮 + 速度同一行 */}
        <div className="replay-controls-row">
          <div className="replay-buttons">
            {!replaying || paused ? (
              <button
                className="replay-btn play"
                onClick={handlePlay}
                disabled={!selectedId && !replaying}
                title="播放"
              >
                <Play size={14} />
              </button>
            ) : (
              <button className="replay-btn pause" onClick={handlePause} title="暂停">
                <Pause size={14} />
              </button>
            )}
            <button
              className="replay-btn stop"
              onClick={handleStop}
              disabled={!replaying}
              title="停止"
            >
              <Square size={14} />
            </button>
          </div>

          <div className="replay-speed">
            {SPEED_OPTIONS.map((s) => (
              <button
                key={s}
                className={`replay-speed-btn ${speed === s ? 'active' : ''}`}
                onClick={() => handleSpeedChange(s)}
              >
                {s}x
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

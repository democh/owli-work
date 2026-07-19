import { useRef, useEffect, useCallback, useState } from 'react'
import { Maximize2, Minimize2 } from 'lucide-react'
import type { BrowserMark } from '@/stores/browserStore'

interface BrowserViewProps {
  getFrame: () => string | null
  frameTick: number
  hasFrame: boolean
  frameSize: { width: number; height: number }
  sessionActive: boolean
  onAction: (action: string, params: Record<string, unknown>) => void
  marks?: BrowserMark[]
  showMarks?: boolean
}

type ViewMode = 'fit' | 'actual'

// Set-of-Marks 固定色板，与后端 mark_overlay.js 保持一致
const MARK_PALETTE = [
  '#e6194B', '#3cb44b', '#4363d8', '#f58231', '#911eb4',
  '#42d4f4', '#f032e6', '#bfef45', '#f59331', '#469990',
  '#dcbeff', '#9A6324', '#800000', '#808000', '#000075',
]

export function BrowserView({ getFrame, frameTick, hasFrame, frameSize, sessionActive, onAction, marks = [], showMarks = true }: BrowserViewProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const viewRef = useRef<HTMLDivElement>(null)
  const sizeRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 })
  const frameIdRef = useRef(0)
  const pendingRef = useRef(false)
  const latestFrameRef = useRef<string | null>(null)
  const [viewMode, setViewMode] = useState<ViewMode>('fit')
  const [containerSize, setContainerSize] = useState({ w: 0, h: 0 })

  // 监视容器尺寸变化（面板拖拽、窗口缩放等）
  useEffect(() => {
    const el = viewRef.current
    if (!el) return
    const update = () => setContainerSize({ w: el.clientWidth, h: el.clientHeight })
    update()
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
  }, [sessionActive, hasFrame])

  // fit 模式：用 JS 计算 contain 尺寸，设置 wrap 的显式宽高
  // 纯 CSS 方案在 flexbox + auto height 父级中 max-height 百分比失效，导致 canvas 溢出被裁剪
  useEffect(() => {
    const wrap = wrapRef.current
    if (!wrap) return

    if (viewMode !== 'fit') {
      // actual 模式：清除内联尺寸，由 CSS 接管（width:auto, 1:1 像素 + 滚动条）
      wrap.style.width = ''
      wrap.style.height = ''
      return
    }

    if (containerSize.w === 0 || containerSize.h === 0 || sizeRef.current.w === 0 || sizeRef.current.h === 0) return

    const frameRatio = sizeRef.current.w / sizeRef.current.h
    const containerRatio = containerSize.w / containerSize.h

    let displayW: number, displayH: number
    if (containerRatio > frameRatio) {
      // 容器更宽 → 高度受限
      displayH = containerSize.h
      displayW = displayH * frameRatio
    } else {
      // 容器更窄 → 宽度受限
      displayW = containerSize.w
      displayH = displayW / frameRatio
    }

    wrap.style.width = `${displayW}px`
    wrap.style.height = `${displayH}px`
  }, [containerSize, viewMode, frameTick])

  // 绘制 screencast 帧到 canvas（createImageBitmap + 帧序号防乱序 + 自动追赶最新帧）
  useEffect(() => {
    if (frameTick === 0) return
    const frame = getFrame()
    if (!frame || !canvasRef.current) return

    latestFrameRef.current = frame
    ++frameIdRef.current

    // 如果已有解码任务在进行，跳过（解码完成后会自动处理最新帧）
    if (pendingRef.current) return
    pendingRef.current = true

    const canvas = canvasRef.current
    const ctx = canvas.getContext('2d')
    if (!ctx) { pendingRef.current = false; return }

    const decodeAndDraw = () => {
      const base64 = latestFrameRef.current
      if (!base64) { pendingRef.current = false; return }

      const myId = frameIdRef.current
      const binary = atob(base64)
      const bytes = new Uint8Array(binary.length)
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
      const blob = new Blob([bytes], { type: 'image/jpeg' })

      createImageBitmap(blob).then(bitmap => {
        if (myId !== frameIdRef.current) {
          // 有更新的帧到达，跳过当前帧，继续解码最新的
          decodeAndDraw()
          return
        }

        // 仅在尺寸变化时重置 canvas
        if (sizeRef.current.w !== bitmap.width || sizeRef.current.h !== bitmap.height) {
          canvas.width = bitmap.width
          canvas.height = bitmap.height
          sizeRef.current = { w: bitmap.width, h: bitmap.height }
        }
        ctx.drawImage(bitmap, 0, 0)
        bitmap.close()
        pendingRef.current = false
      }).catch(() => {
        pendingRef.current = false
      })
    }

    decodeAndDraw()
  }, [frameTick, getFrame])

  // 用户点击事件转发
  const handleClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!sessionActive || !canvasRef.current) return

    const canvas = canvasRef.current
    const rect = canvas.getBoundingClientRect()

    let x: number, y: number
    if (viewMode === 'fit') {
      const scaleX = canvas.width / rect.width
      const scaleY = canvas.height / rect.height
      x = Math.round((e.clientX - rect.left) * scaleX)
      y = Math.round((e.clientY - rect.top) * scaleY)
    } else {
      const scaleX = canvas.width / rect.width
      const scaleY = canvas.height / rect.height
      x = Math.round((e.clientX - rect.left) * scaleX)
      y = Math.round((e.clientY - rect.top) * scaleY)
    }

    onAction('click_coordinates', { x, y })
  }, [sessionActive, frameSize, onAction, viewMode])

  if (!sessionActive) {
    return (
      <div className="browser-view-placeholder">
        <p>浏览器未启动</p>
        <p className="text-sm opacity-60">LLM 调用 browser_open 后将在此显示页面</p>
      </div>
    )
  }

  if (!hasFrame) {
    return (
      <div className="browser-view-placeholder">
        <div className="browser-loading-spinner" />
        <p>等待页面加载...</p>
      </div>
    )
  }

  return (
    <div ref={viewRef} className={`browser-view ${viewMode === 'actual' ? 'actual' : ''}`}>
      <div ref={wrapRef} className="browser-canvas-wrap">
        <canvas
          ref={canvasRef}
          className="browser-canvas"
          onClick={handleClick}
          title="点击操作页面"
        />
        {showMarks && marks.length > 0 && (
          <div
            className="browser-marks-overlay"
            style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}
          >
            {marks.map((m) => {
              const color = MARK_PALETTE[(m.mark - 1) % MARK_PALETTE.length]
              const left = (m.bbox.x / frameSize.width) * 100
              const top = (m.bbox.y / frameSize.height) * 100
              const width = (m.bbox.width / frameSize.width) * 100
              const height = (m.bbox.height / frameSize.height) * 100
              return (
                <div key={m.mark} style={{ position: 'absolute', left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%` }}>
                  <div style={{ position: 'absolute', inset: 0, border: `2px solid ${color}`, boxSizing: 'border-box', background: `${color}18` }} />
                  <div style={{ position: 'absolute', left: 0, top: '-16px', background: color, color: '#fff', font: 'bold 12px/14px sans-serif', padding: '0 4px', borderRadius: '3px', whiteSpace: 'nowrap' }}>
                    {m.mark}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
      <button
        className="browser-view-toggle"
        onClick={() => setViewMode(m => m === 'fit' ? 'actual' : 'fit')}
        title={viewMode === 'fit' ? '原始大小 (可滚动)' : '适应宽度'}
      >
        {viewMode === 'fit' ? <Maximize2 size={14} /> : <Minimize2 size={14} />}
        <span>{viewMode === 'fit' ? '1:1' : '适应'}</span>
      </button>
    </div>
  )
}

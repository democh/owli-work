/**
 * Mermaid 图表渲染组件：支持缩放、拖动、代码视图。
 */
import { useEffect, useRef, useState } from 'react'
import mermaid from 'mermaid'
import { Eye, Code, ZoomIn, ZoomOut } from 'lucide-react'
import { hljs } from './shared'

// 初始化 mermaid
mermaid.initialize({
  startOnLoad: false,
  theme: 'neutral',
  fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, sans-serif',
  fontSize: 14,
  securityLevel: 'loose',
  flowchart: { curve: 'basis', htmlLabels: true },
  sequence: { mirrorActors: false, messageFontSize: 13 },
})

type MermaidView = 'preview' | 'code'

let mermaidId = 0

export function MermaidBlock({ code }: { code: string }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const codeRef = useRef<HTMLElement>(null)
  const [svg, setSvg] = useState<string>('')
  const [error, setError] = useState<string>('')
  const [loading, setLoading] = useState(true)
  const [view, setView] = useState<MermaidView>('preview')
  const [zoom, setZoom] = useState(1)
  const [offset, setOffset] = useState({ x: 0, y: 0 })
  const contentRef = useRef<HTMLDivElement>(null)
  const isDragging = useRef(false)
  const dragState = useRef<{ startX: number; startY: number; origX: number; origY: number }>({
    startX: 0, startY: 0, origX: 0, origY: 0,
  })

  useEffect(() => {
    if (!code.trim()) return
    setLoading(true)
    const id = `mermaid-${mermaidId++}`
    mermaid.render(id, code)
      .then(({ svg }) => { setSvg(svg); setLoading(false) })
      .catch((e) => { setError(String(e.message || e)); setLoading(false) })
  }, [code])

  // 代码视图时高亮
  useEffect(() => {
    if (view === 'code' && codeRef.current) {
      try {
        hljs.highlightElement(codeRef.current)
      } catch { /* ignore */ }
    }
  }, [view])

  // 滚轮缩放
  const handleWheel = (e: React.WheelEvent) => {
    if (!e.ctrlKey && !e.metaKey) return
    e.preventDefault()
    setZoom((z) => Math.min(3, Math.max(0.25, z + (e.deltaY < 0 ? 0.1 : -0.1))))
  }

  // 拖动平移
  const handleMouseDown = (e: React.MouseEvent) => {
    if (zoom <= 1) return
    e.preventDefault()
    isDragging.current = true
    contentRef.current?.classList.add('mermaid-dragging')
    dragState.current = { startX: e.clientX, startY: e.clientY, origX: offset.x, origY: offset.y }
  }
  const handleMouseMove = (e: React.MouseEvent) => {
    if (!isDragging.current) return
    const ds = dragState.current
    setOffset({ x: ds.origX + (e.clientX - ds.startX), y: ds.origY + (e.clientY - ds.startY) })
  }
  const handleMouseUp = () => {
    isDragging.current = false
    contentRef.current?.classList.remove('mermaid-dragging')
  }

  const zoomIn = () => setZoom((z) => Math.min(3, +(z + 0.25).toFixed(2)))
  const zoomOut = () => setZoom((z) => Math.max(0.25, +(z - 0.25).toFixed(2)))
  const zoomReset = () => { setZoom(1); setOffset({ x: 0, y: 0 }) }

  if (error) {
    return (
      <div className="mermaid-block mermaid-error-block">
        <div className="mermaid-toolbar">
          <span className="mermaid-label">Mermaid</span>
          <span className="mermaid-error-label">渲染失败</span>
        </div>
        <pre className="mermaid-error">
          <code>{code}</code>
          <div className="mermaid-error-msg">{error}</div>
        </pre>
      </div>
    )
  }

  const canDrag = zoom > 1

  return (
    <div className="mermaid-block" ref={containerRef}>
      <div className="mermaid-toolbar">
        <span className="mermaid-label">Mermaid</span>
        <div className="mermaid-view-toggle">
          <button
            className={`mermaid-view-btn${view === 'preview' ? ' active' : ''}`}
            onClick={() => setView('preview')}
            title="查看图表"
          >
            <Eye size={14} />
            <span>图表</span>
          </button>
          <button
            className={`mermaid-view-btn${view === 'code' ? ' active' : ''}`}
            onClick={() => setView('code')}
            title="查看代码"
          >
            <Code size={14} />
            <span>代码</span>
          </button>
        </div>
        {view === 'preview' && !loading && (
          <div className="mermaid-zoom-controls">
            <button className="mermaid-zoom-btn" onClick={zoomOut} title="缩小" disabled={zoom <= 0.25}><ZoomOut size={14} /></button>
            <span className="mermaid-zoom-label" onClick={zoomReset} title="点击重置">{Math.round(zoom * 100)}%</span>
            <button className="mermaid-zoom-btn" onClick={zoomIn} title="放大" disabled={zoom >= 3}><ZoomIn size={14} /></button>
          </div>
        )}
      </div>
      {view === 'preview' ? (
        <div
          ref={contentRef}
          className={`mermaid-content${canDrag ? ' mermaid-draggable' : ''}`}
          onWheel={handleWheel}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={handleMouseUp}
        >
          {loading ? (
            <div className="mermaid-skeleton">
              <div className="mermaid-skeleton-bar" />
              <div className="mermaid-skeleton-bar short" />
            </div>
          ) : (
            <div
              className="mermaid-svg-wrapper"
              style={{
                transform: `translate(${offset.x}px, ${offset.y}px) scale(${zoom})`,
                transformOrigin: 'top center',
              }}
              dangerouslySetInnerHTML={{ __html: svg }}
            />
          )}
        </div>
      ) : (
        <div className="mermaid-code-view">
          <pre>
            <code ref={codeRef} className="language-mermaid">{code}</code>
          </pre>
        </div>
      )}
    </div>
  )
}

/**
 * PlantUML / D2 图表渲染组件（via 本地代理 / kroki.io）。
 */
import { useEffect, useRef, useState } from 'react'
import { Eye, Code } from 'lucide-react'
import { hljs, renderDiagram, type DiagramView } from './shared'

export function PlantUMLBlock({ code }: { code: string }) {
  const [svg, setSvg] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [view, setView] = useState<DiagramView>('preview')
  const codeRef = useRef<HTMLElement>(null)

  useEffect(() => {
    if (!code.trim()) return
    setLoading(true)
    renderDiagram('plantuml', code)
      .then(svgText => { setSvg(svgText); setLoading(false) })
      .catch(e => { setError(String(e.message || e)); setLoading(false) })
    return () => { setLoading(false) }
  }, [code])

  useEffect(() => {
    if (view === 'code' && codeRef.current) {
      try { hljs.highlightElement(codeRef.current) } catch { /* ignore */ }
    }
  }, [view])

  return (
    <div className="diagram-block plantuml-block">
      <div className="diagram-toolbar">
        <span className="diagram-label">PlantUML</span>
        {error && <span className="diagram-error-label">渲染失败</span>}
        <div className="diagram-view-toggle">
          <button className={`diagram-view-btn${view === 'preview' ? ' active' : ''}`} onClick={() => setView('preview')}>
            <Eye size={14} />
            <span>图表</span>
          </button>
          <button className={`diagram-view-btn${view === 'code' ? ' active' : ''}`} onClick={() => setView('code')}>
            <Code size={14} />
            <span>代码</span>
          </button>
        </div>
      </div>
      {view === 'preview' ? (
        loading ? (
          <div className="diagram-loading"><div className="diagram-skeleton-bar" /></div>
        ) : error ? (
          <div className="diagram-error">
            <pre><code>{code}</code></pre>
            <div className="diagram-error-msg">{error}</div>
          </div>
        ) : (
          <div className="diagram-content" dangerouslySetInnerHTML={{ __html: svg }} />
        )
      ) : (
        <div className="diagram-code-view">
          <pre><code ref={codeRef} className="language-plantuml">{code}</code></pre>
        </div>
      )}
    </div>
  )
}

export function D2Block({ code }: { code: string }) {
  const [svg, setSvg] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [view, setView] = useState<DiagramView>('preview')
  const codeRef = useRef<HTMLElement>(null)

  useEffect(() => {
    if (!code.trim()) return
    setLoading(true)
    renderDiagram('d2', code)
      .then(svgText => { setSvg(svgText); setLoading(false) })
      .catch(e => { setError(String(e.message || e)); setLoading(false) })
    return () => { setLoading(false) }
  }, [code])

  useEffect(() => {
    if (view === 'code' && codeRef.current) {
      try { hljs.highlightElement(codeRef.current) } catch { /* ignore */ }
    }
  }, [view])

  return (
    <div className="diagram-block d2-block">
      <div className="diagram-toolbar">
        <span className="diagram-label">D2</span>
        {error && <span className="diagram-error-label">渲染失败</span>}
        <div className="diagram-view-toggle">
          <button className={`diagram-view-btn${view === 'preview' ? ' active' : ''}`} onClick={() => setView('preview')}>
            <Eye size={14} />
            <span>图表</span>
          </button>
          <button className={`diagram-view-btn${view === 'code' ? ' active' : ''}`} onClick={() => setView('code')}>
            <Code size={14} />
            <span>代码</span>
          </button>
        </div>
      </div>
      {view === 'preview' ? (
        loading ? (
          <div className="diagram-loading"><div className="diagram-skeleton-bar" /></div>
        ) : error ? (
          <div className="diagram-error">
            <pre><code>{code}</code></pre>
            <div className="diagram-error-msg">{error}</div>
          </div>
        ) : (
          <div className="diagram-content" dangerouslySetInnerHTML={{ __html: svg }} />
        )
      ) : (
        <div className="diagram-code-view">
          <pre><code ref={codeRef} className="language-d2">{code}</code></pre>
        </div>
      )}
    </div>
  )
}

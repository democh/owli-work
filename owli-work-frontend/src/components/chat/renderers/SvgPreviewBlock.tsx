/**
 * SVG 实时预览组件：预览/代码切换 + 复制。
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import { Eye, Code, Check, Copy } from 'lucide-react'
import { hljs, type DiagramView } from './shared'

export function SvgPreviewBlock({ code }: { code: string }) {
  const [view, setView] = useState<DiagramView>('preview')
  const codeRef = useRef<HTMLElement>(null)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (view === 'code' && codeRef.current) {
      try { hljs.highlightElement(codeRef.current) } catch { /* ignore */ }
    }
  }, [view])

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      const ta = document.createElement('textarea')
      ta.value = code; ta.style.position = 'fixed'; ta.style.opacity = '0'
      document.body.appendChild(ta); ta.select(); document.execCommand('copy')
      document.body.removeChild(ta); setCopied(true); setTimeout(() => setCopied(false), 2000)
    }
  }, [code])

  return (
    <div className="diagram-block svg-preview-block">
      <div className="diagram-toolbar">
        <span className="diagram-label">SVG</span>
        <div className="diagram-view-toggle">
          <button className={`diagram-view-btn${view === 'preview' ? ' active' : ''}`} onClick={() => setView('preview')}>
            <Eye size={14} />
            <span>预览</span>
          </button>
          <button className={`diagram-view-btn${view === 'code' ? ' active' : ''}`} onClick={() => setView('code')}>
            <Code size={14} />
            <span>代码</span>
          </button>
          <button className="diagram-view-btn" onClick={handleCopy} title={copied ? '已复制' : '复制代码'}>
            {copied ? (
              <><Check size={14} /><span>已复制</span></>
            ) : (
              <><Copy size={14} /><span>复制</span></>
            )}
          </button>
        </div>
      </div>
      {view === 'preview' ? (
        <div className="diagram-content svg-preview-content">
          <div dangerouslySetInnerHTML={{ __html: code }} />
        </div>
      ) : (
        <div className="diagram-code-view">
          <pre><code ref={codeRef} className="language-xml">{code}</code></pre>
        </div>
      )}
    </div>
  )
}

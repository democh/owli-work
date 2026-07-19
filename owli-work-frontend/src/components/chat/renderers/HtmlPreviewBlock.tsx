/**
 * HTML 代码块组件：代码高亮 + 复制 + 新窗口预览。
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import { Check, Copy, ExternalLink } from 'lucide-react'
import { hljs } from './shared'

export function HtmlPreviewBlock({ code }: { code: string }) {
  const codeRef = useRef<HTMLElement>(null)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (codeRef.current) {
      try { hljs.highlightElement(codeRef.current) } catch { /* ignore */ }
    }
  }, [])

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

  const openInNewWindow = () => {
    const blob = new Blob([code], { type: 'text/html' })
    const url = URL.createObjectURL(blob)
    window.open(url, '_blank', 'width=900,height=700')
  }

  return (
    <div className="diagram-block html-preview-block">
      <div className="diagram-toolbar">
        <span className="diagram-label">HTML</span>
        <div className="diagram-view-toggle">
          <button className="diagram-view-btn" onClick={handleCopy} title={copied ? '已复制' : '复制代码'}>
            {copied ? (
              <><Check size={14} /><span>已复制</span></>
            ) : (
              <><Copy size={14} /><span>复制</span></>
            )}
          </button>
          <button className="diagram-view-btn" onClick={openInNewWindow} title="在新窗口预览">
            <ExternalLink size={14} />
            <span>展开</span>
          </button>
        </div>
      </div>
      <div className="diagram-code-view">
        <pre><code ref={codeRef} className="language-html">{code}</code></pre>
      </div>
    </div>
  )
}

/**
 * 文件预览渲染器
 *
 * 接收 path 和 filename，按文件类型加载并渲染内容：
 * - markdown: MarkdownContent 组件（支持 ECharts/Mermaid/KaTeX 等）
 * - html: sandboxed iframe 安全隔离
 * - image: <img> 标签
 * - code: 语法高亮 <pre><code>
 *
 * 按需加载：组件挂载时才请求文件内容。
 */
import { useState, useEffect, useRef } from 'react'
import { Loader2, AlertCircle } from 'lucide-react'
import { getPreviewType } from '@/lib/fileUtils'
import { MarkdownContent } from './MarkdownContent'
import { hljs, API_BASE } from './renderers/shared'

interface FilePreviewProps {
  path: string
  filename: string
}

export function FilePreview({ path, filename }: FilePreviewProps) {
  const [content, setContent] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const codeRef = useRef<HTMLElement>(null)

  const previewType = getPreviewType(filename)
  const downloadUrl = `${API_BASE}/api/download?path=${encodeURIComponent(path)}`

  useEffect(() => {
    let cancelled = false

    // 图片类型不需要获取文本内容，直接用 URL
    if (previewType === 'image') {
      setLoading(false)
      return
    }

    setLoading(true)
    setError(null)

    fetch(`${API_BASE}/api/file/read?path=${encodeURIComponent(path)}`)
      .then(async (resp) => {
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({ detail: resp.statusText }))
          throw new Error(err.detail || `HTTP ${resp.status}`)
        }
        return resp.json()
      })
      .then((data) => {
        if (cancelled) return
        setContent(data.content || '')
        setLoading(false)
      })
      .catch((e) => {
        if (cancelled) return
        setError(e instanceof Error ? e.message : String(e))
        setLoading(false)
      })

    return () => { cancelled = true }
  }, [path, previewType])

  // 代码类型：加载后进行语法高亮
  useEffect(() => {
    if (previewType === 'code' && content && codeRef.current && !loading) {
      try { hljs.highlightElement(codeRef.current) } catch { /* ignore */ }
    }
  }, [content, previewType, loading])

  if (loading) {
    return (
      <div className="file-card-preview-loading">
        <Loader2 size={18} className="fcc-spinner" />
        <span>加载预览...</span>
      </div>
    )
  }

  if (error) {
    return (
      <div className="file-card-preview-error">
        <AlertCircle size={16} style={{ verticalAlign: 'middle', marginRight: 4 }} />
        预览加载失败: {error}
      </div>
    )
  }

  switch (previewType) {
    case 'markdown':
      return <MarkdownContent text={content || ''} />

    case 'html':
      return (
        <iframe
          srcDoc={content || ''}
          sandbox="allow-scripts allow-same-origin"
          title={`预览: ${filename}`}
        />
      )

    case 'image':
      return (
        <img
          src={downloadUrl}
          alt={filename}
          loading="lazy"
          onError={(e) => {
            (e.currentTarget as HTMLImageElement).style.display = 'none'
            const parent = e.currentTarget.parentElement
            if (parent) parent.innerHTML = '<span style="color:hsl(var(--muted-foreground))">图片加载失败</span>'
          }}
        />
      )

    case 'code': {
      const ext = (filename.split('.').pop() || '').toLowerCase()
      return (
        <pre>
          <code ref={codeRef} className={`language-${ext}`}>{content}</code>
        </pre>
      )
    }

    default:
      return (
        <div className="file-card-preview-error">
          此文件类型不支持预览，请下载后查看
        </div>
      )
  }
}

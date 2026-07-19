/**
 * Admonition 提示块：类型定义、图标、标签、文本提取工具。
 */
import type { ReactNode } from 'react'
import { Info, Lightbulb, CheckCircle2, AlertTriangle } from 'lucide-react'

export type AdmonitionType = 'note' | 'tip' | 'important' | 'warning' | 'caution'

export const ADMONITION_ICONS: Record<AdmonitionType, ReactNode> = {
  note: <Info size={16} />,
  tip: <Lightbulb size={16} />,
  important: <CheckCircle2 size={16} />,
  warning: <AlertTriangle size={16} />,
  caution: <AlertTriangle size={16} />,
}

export const ADMONITION_LABELS: Record<AdmonitionType, string> = {
  note: '注意', tip: '提示', important: '重要', warning: '警告', caution: '注意',
}

function extractTextContent(node: ReactNode): string {
  if (typeof node === 'string') return node
  if (typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractTextContent).join('')
  if (node && typeof node === 'object' && 'props' in node)
    return extractTextContent((node as { props: { children?: ReactNode } }).props.children)
  return ''
}

export function stripAdmonitionHead(children: ReactNode): ReactNode {
  const arr = Array.isArray(children) ? children : [children]
  if (arr.length === 0) return null
  const first = arr[0]
  if (first && typeof first === 'object' && 'props' in first) {
    const text = extractTextContent(first)
    if (/^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]/i.test(text)) {
      const cleaned = text.replace(/^\s*\[!\w+\]\s*\n?/, '')
      if (!cleaned.trim()) return arr.slice(1)
      return [<span key="adm-body">{cleaned}</span>, ...arr.slice(1)]
    }
  }
  return children
}

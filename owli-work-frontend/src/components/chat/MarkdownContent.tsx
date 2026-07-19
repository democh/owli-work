/**
 * Markdown 渲染主组件：
 * - 代码语法高亮（highlight.js）
 * - Mermaid / ECharts / PlantUML / D2 / HTML / SVG 图表渲染
 * - GFM 表格 / 任务列表 / KaTeX 数学公式
 * - 流式光标
 *
 * 各图表渲染器已拆分至 renderers/ 目录下独立模块。
 */
import { memo, type ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkBreaks from 'remark-breaks'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'highlight.js/styles/vs2015.css'
import 'katex/dist/katex.min.css'

// 导入共享模块（触发 hljs 语言注册等全局副作用）
import './renderers/shared'

// 导入各渲染器组件
import { MermaidBlock } from './renderers/MermaidBlock'
import { ChartBlock } from './renderers/ChartBlock'
import { PlantUMLBlock, D2Block } from './renderers/DiagramBlock'
import { HtmlPreviewBlock } from './renderers/HtmlPreviewBlock'
import { SvgPreviewBlock } from './renderers/SvgPreviewBlock'
import { CodeBlock } from './renderers/CodeBlock'
import {
  type AdmonitionType,
  ADMONITION_ICONS,
  ADMONITION_LABELS,
  stripAdmonitionHead,
} from './renderers/Admonition'

// ── 文本提取工具 ──────────────────────────────────
function extractText(node: ReactNode): string {
  if (typeof node === 'string') return node
  if (typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractText).join('')
  if (node && typeof node === 'object' && 'props' in node) {
    return extractText((node as { props: { children?: ReactNode } }).props.children)
  }
  return ''
}

// ── react-markdown 自定义组件 ──────────────────────────────────
const markdownComponents: Components = {
  code({ className, children, ...rest }) {
    const text = extractText(children)
    // 判断是否为代码块（pre 包裹）
    const match = /language-(\w+)/.exec(className || '')
    const lang = match ? match[1] : ''

    // 无语言且无换行 → 行内代码
    if (!lang && !text.includes('\n')) {
      return (
        <code className={className} {...rest}>
          {children}
        </code>
      )
    }

    // Mermaid
    if (lang === 'mermaid') {
      return <MermaidBlock code={text} />
    }

    // ECharts 数据图表
    if (lang === 'chart') {
      return <ChartBlock code={text} />
    }

    // PlantUML 图表
    if (lang === 'plantuml' || lang === 'puml') {
      return <PlantUMLBlock code={text} />
    }

    // D2 图表
    if (lang === 'd2') {
      return <D2Block code={text} />
    }

    // HTML 实时预览
    if (lang === 'html') {
      return <HtmlPreviewBlock code={text} />
    }

    // SVG 实时预览
    if (lang === 'svg') {
      return <SvgPreviewBlock code={text} />
    }

    // 普通代码块
    return <CodeBlock language={lang} code={text} />
  },
  blockquote({ children, ...rest }) {
    const text = extractText(children)
    const match = /^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]/i.exec(text.trim())
    if (match) {
      const type = match[1].toLowerCase() as AdmonitionType
      const body = stripAdmonitionHead(children)
      return (
        <div className={`admonition admonition-${type}`}>
          <div className="admonition-header">
            <span className="admonition-icon">{ADMONITION_ICONS[type]}</span>
            <span className="admonition-title">{ADMONITION_LABELS[type]}</span>
          </div>
          <div className="admonition-body">{body}</div>
        </div>
      )
    }
    return <blockquote {...rest}>{children}</blockquote>
  },
}

// ── 主组件 ─────────────────────────────────────────────────────
interface MarkdownContentProps {
  text: string
  streaming?: boolean
}

export const MarkdownContent = memo(function MarkdownContent({ text, streaming }: MarkdownContentProps) {
  return (
    <div className={`markdown-content${streaming ? ' streaming' : ''}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkBreaks, remarkMath]}
        rehypePlugins={[rehypeKatex]}
        components={markdownComponents}
      >
        {text}
      </ReactMarkdown>
      {streaming && <span className="stream-cursor" />}
    </div>
  )
})

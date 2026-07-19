/**
 * 通用工具调用块（非文件操作）
 *
 * 展示设计：
 * - 头部：状态图标 + 工具中文名 + 关键参数摘要（非 JSON）+ 耗时 + 展开箭头
 * - 展开后：参数以「标签: 值」行或代码片段块展示；结果带标签分区
 * - 文件操作（read/write/edit_file）由 FileChangeCard 渲染，不进入此组件
 */
import { useState, useEffect, useRef, type ReactNode } from 'react'
import {
  ChevronRight, Check, X, Loader2,
  Terminal, Search, Globe, Folder, FileSearch, Code2, ListChecks,
  type LucideIcon,
} from 'lucide-react'
import { DiffView } from './DiffView'

interface ToolBlockProps {
  name: string
  args: Record<string, unknown> | string
  result?: string
}

// ── 工具元数据：中文标签 + 图标 + 关键参数键 ──

interface ToolMeta {
  label: string
  icon: LucideIcon
  /** 用于头部摘要的关键参数键；空字符串表示无关键参数 */
  primary: string
}

const TOOL_META: Record<string, ToolMeta> = {
  run_shell: { label: '执行命令', icon: Terminal, primary: 'command' },
  web_search: { label: '搜索', icon: Search, primary: 'query' },
  fetch_page: { label: '抓取网页', icon: Globe, primary: 'url' },
  list_dir: { label: '列目录', icon: Folder, primary: 'path' },
  glob: { label: '查找文件', icon: FileSearch, primary: 'pattern' },
  grep: { label: '搜索内容', icon: Search, primary: 'pattern' },
  run_code: { label: '运行代码', icon: Code2, primary: 'language' },
  update_plan: { label: '更新计划', icon: ListChecks, primary: '' },
}

const DEFAULT_META: ToolMeta = { label: '', icon: ChevronRight, primary: '' }

function getToolMeta(name: string): ToolMeta {
  return TOOL_META[name] ?? { ...DEFAULT_META, label: name }
}

// ── 参数提取与格式化 ──

function argStr(args: Record<string, unknown> | string, key: string): string {
  if (typeof args === 'string') return args
  const v = args[key]
  if (typeof v === 'string') return v
  if (v == null) return ''
  return String(v)
}

/** 头部摘要：关键参数值（截断）。 */
function buildSummary(name: string, args: Record<string, unknown> | string): string {
  const meta = getToolMeta(name)
  if (!meta.primary) return ''
  const val = argStr(args, meta.primary)
  if (!val) return ''
  // 多行取首行；过长截断
  const firstLine = val.split('\n')[0].trim()
  return firstLine.length > 72 ? firstLine.slice(0, 72) + '…' : firstLine
}

/** 判断参数值是否为「长文本」（命令/代码/内容），需用代码块展示。 */
function isLongText(key: string): boolean {
  return key === 'command' || key === 'code' || key === 'content' || key === 'old_text' || key === 'new_text'
}

/** 参数中文标签映射。 */
const ARG_LABELS: Record<string, string> = {
  command: '命令',
  query: '查询',
  url: 'URL',
  path: '路径',
  pattern: '模式',
  include: '文件过滤',
  language: '语言',
  code: '代码',
  content: '内容',
  steps: '步骤',
  cwd: '工作目录',
}

function argLabel(key: string): string {
  return ARG_LABELS[key] ?? key
}

/** 渲染展开后的参数区域：键值行 + 代码片段块。 */
function renderArgsBody(args: Record<string, unknown> | string): ReactNode {
  if (typeof args === 'string') {
    return (
      <div className="tool-arg-block">
        <pre className="tool-code-snippet">{args}</pre>
      </div>
    )
  }
  const entries = Object.entries(args).filter(([, v]) => v != null && v !== '')
  if (entries.length === 0) return null

  return (
    <div className="tool-args-grid">
      {entries.map(([key, val]) => {
        const strVal = typeof val === 'string' ? val : typeof val === 'object' ? JSON.stringify(val) : String(val)
        if (isLongText(key)) {
          return (
            <div key={key} className="tool-arg-row tool-arg-row-code">
              <span className="tool-arg-label">{argLabel(key)}</span>
              <pre className="tool-code-snippet">{strVal}</pre>
            </div>
          )
        }
        // 短值：单行键值
        const display = strVal.length > 120 ? strVal.slice(0, 120) + '…' : strVal
        return (
          <div key={key} className="tool-arg-row">
            <span className="tool-arg-label">{argLabel(key)}</span>
            <span className="tool-arg-value">{display}</span>
          </div>
        )
      })}
    </div>
  )
}

/** 从结果文本中提取 diff 内容（支持 ```diff 代码块和原始 unified diff 格式） */
function extractDiffFromResult(result?: string): string {
  if (!result) return ''
  // 先尝试提取 ```diff ... ``` 代码块
  const fenced = result.match(/```diff\n([\s\S]*?)\n```/)
  if (fenced) return fenced[1].trim()
  // 检测是否为纯 unified diff 输出（包含 --- / +++ / @@ 头）
  if (result.includes('--- ') && result.includes('+++ ') && result.includes('@@ ')) {
    return result.trim()
  }
  return ''
}

/** 渲染结果区域：如果包含 diff 内容则用 DiffView，否则用普通 pre */
function renderResult(result: string, isError: boolean): ReactNode {
  const diffContent = extractDiffFromResult(result)
  if (diffContent) {
    // 如果结果除了 diff 还有其他内容，分开渲染
    const nonDiffPart = result
      .replace(/```diff\n[\s\S]*?\n```/, '')
      .trim()
    return (
      <>
        {nonDiffPart && <pre className={`tool-result-pre${isError ? ' err' : ' ok'}`}>{nonDiffPart}</pre>}
        <DiffView diff={diffContent} defaultExpanded={false} />
      </>
    )
  }
  return <pre className={`tool-result-pre${isError ? ' err' : ' ok'}`}>{result}</pre>
}

// ── 组件 ──

export function ToolBlock({ name, args, result }: ToolBlockProps) {
  const [expanded, setExpanded] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const startRef = useRef(Date.now())
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)

  useEffect(() => {
    if (!result) {
      startRef.current = Date.now()
      timerRef.current = setInterval(() => {
        setElapsed(Date.now() - startRef.current)
      }, 100)
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current)
    }
  }, [result])

  useEffect(() => {
    if (result && timerRef.current) {
      clearInterval(timerRef.current)
      timerRef.current = null
      setElapsed(Date.now() - startRef.current)
    }
  }, [result])

  const meta = getToolMeta(name)
  const Icon = meta.icon
  const summary = buildSummary(name, args)
  const isError = result?.startsWith('Error:')
  const isRunning = !result
  const elapsedStr = elapsed < 1000 ? `${elapsed}ms` : `${(elapsed / 1000).toFixed(1)}s`
  const hasBody = (typeof args === 'object' && Object.keys(args as Record<string, unknown>).length > 0) || typeof args === 'string' || !!result

  return (
    <div className={`tool-block${expanded ? ' expanded' : ''}${isRunning ? ' running' : ''}${isError ? ' error' : ''}`}>
      <div className="tool-header" onClick={() => hasBody && setExpanded(!expanded)}>
        <span className="tool-status-icon">
          {isRunning ? (
            <Loader2 size={14} className="tool-spinner" />
          ) : isError ? (
            <X size={14} className="tool-icon-error" />
          ) : (
            <Check size={14} className="tool-icon-success" />
          )}
        </span>
        <span className="tool-meta-icon">
          <Icon size={13} />
        </span>
        <span className="tool-name">{meta.label}</span>
        {summary && <span className="tool-args">{summary}</span>}
        <span className="tool-elapsed">{elapsedStr}</span>
        {hasBody && (
          <span className="tool-chevron">
            <ChevronRight size={12} />
          </span>
        )}
      </div>
      {expanded && hasBody && (
        <div className="tool-body">
          {renderArgsBody(args) && (
            <div className="tool-body-section">
              <div className="tool-body-section-label">参数</div>
              {renderArgsBody(args)}
            </div>
          )}
          {result && (
            <div className="tool-body-section">
              <div className="tool-body-section-label">{isError ? '错误' : '结果'}</div>
              {renderResult(result, !!isError)}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

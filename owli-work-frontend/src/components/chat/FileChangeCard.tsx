/**
 * 对话流文件操作专属卡片
 *
 * 为 read_file / write_file / edit_file 工具调用渲染紧凑卡片：
 * 图标 + 操作类型（读取/新建/写入/编辑）+ 文件名 + diff 统计（+X/-Y 行）+ 状态。
 * 点击卡片在编辑器打开对应文件（写/编辑时自动进入 Git Diff 视图）。
 *
 * diff 统计由后端计算并嵌入 result 文本（如 [+12/-3 行]），解析后以绿/红徽章展示。
 * 因 result 随 tool block 持久化，会话刷新后统计仍保留。
 */
import { useState } from 'react'
import { FilePlus, FilePen, FileSearch, Check, X, Loader2, ArrowUp, ArrowDown, ChevronDown, ChevronRight } from 'lucide-react'
import { useEditorStore } from '@/stores/editorStore'
import { DiffView } from './DiffView'

interface FileChangeCardProps {
  name: string // read_file | write_file | edit_file
  args: Record<string, unknown> | string
  result?: string
}

/** 从 args 中提取文件路径。 */
function extractPath(args: Record<string, unknown> | string): string {
  if (typeof args === 'object' && args) {
    const p = (args as Record<string, unknown>).path
    if (typeof p === 'string') return p
  }
  return ''
}

function basename(path: string): string {
  const parts = path.replace(/\\/g, '/').split('/')
  return parts[parts.length - 1] || path
}

function detectEditorType(path: string): 'code' | 'md' {
  return /\.(md|markdown)$/i.test(path) ? 'md' : 'code'
}

/** 从结果文本解析操作摘要（替换处数 / 写入字符数）。 */
function parseSummary(name: string, result?: string): string {
  if (!result) return ''
  if (name === 'edit_file') {
    const m = result.match(/已替换\s*(\d+)\s*处/)
    if (m) return `替换 ${m[1]} 处`
  }
  if (name === 'write_file') {
    const m = result.match(/已写入\s*(\d+)\s*字符/)
    if (m) return `${m[1]} 字符`
  }
  return ''
}

/** 从结果文本解析 diff 行级统计 [+X/-Y 行] 或 [+X 行]。
 *  返回 { added, deleted }，无法解析时均为 null。 */
function parseDiffStats(result?: string): { added: number; deleted: number } | null {
  if (!result) return null
  // 匹配 [+12/-3 行] 或 [+12 行]
  const m = result.match(/\[\+(\d+)(?:\/-(\d+))?\s*行\]/)
  if (!m) return null
  return {
    added: parseInt(m[1], 10) || 0,
    deleted: m[2] ? parseInt(m[2], 10) || 0 : 0,
  }
}

/** 从结果文本中提取 ```diff ... ``` 代码块中的 diff 内容。 */
function extractDiff(result?: string): string {
  if (!result) return ''
  const m = result.match(/```diff\n([\s\S]*?)\n```/)
  return m ? m[1].trim() : ''
}

export function FileChangeCard({ name, args, result }: FileChangeCardProps) {
  const [showDiff, setShowDiff] = useState(false)
  const path = extractPath(args)
  const filename = path ? basename(path) : '(未知文件)'
  const isError = result?.startsWith('Error:')
  const isRunning = !result

  // 操作元信息：图标 + 标签
  const isEdit = name === 'edit_file'
  const isWrite = name === 'write_file'
  const isRead = name === 'read_file'
  const opLabel = isEdit ? '编辑' : isWrite ? '写入' : isRead ? '读取' : '文件'
  const Icon = isEdit ? FilePen : isWrite ? FilePlus : FileSearch

  const summary = parseSummary(name, result)
  const diffStats = parseDiffStats(result)
  const diffText = extractDiff(result)
  const wantDiff = isEdit || isWrite

  const handleClick = () => {
    if (!path) return
    useEditorStore.getState().openFileForAgent(path, detectEditorType(path), { diff: wantDiff })
  }

  return (
    <div className={`file-change-card-wrapper${showDiff && diffText ? ' has-diff' : ''}`}>
      <div
        className={`file-change-card${isRunning ? ' running' : ''}${isError ? ' error' : ''}`}
        onClick={handleClick}
        title={path ? `点击在编辑器中打开：${path}` : filename}
        role="button"
      >
        <span className="fcc-icon">
          <Icon size={16} />
        </span>
        <span className="fcc-op">{opLabel}</span>
        <span className="fcc-name">{filename}</span>
        {summary && <span className="fcc-summary">{summary}</span>}
        {/* diff 行级统计徽章 */}
        {diffStats && !isError && (
          <span className="fcc-diff-stats">
            <span className="fcc-diff-added" title="新增行数">
              <ArrowUp size={11} />
              {diffStats.added}
            </span>
            {diffStats.deleted > 0 && (
              <span className="fcc-diff-deleted" title="删除行数">
                <ArrowDown size={11} />
                {diffStats.deleted}
              </span>
            )}
          </span>
        )}
        <span className="fcc-status">
          {isRunning ? (
            <Loader2 size={13} className="fcc-spinner" />
          ) : isError ? (
            <X size={13} className="fcc-status-error" />
          ) : (
            <Check size={13} className="fcc-status-ok" />
          )}
        </span>
        {/* diff 展开按钮 */}
        {diffText && !isError && (
          <span
            className="fcc-expand-toggle"
            onClick={(e) => { e.stopPropagation(); setShowDiff(!showDiff) }}
            title={showDiff ? '收起 Diff' : '查看 Diff'}
          >
            {showDiff ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          </span>
        )}
      </div>
      {/* 展开的 diff 视图 */}
      {showDiff && diffText && (
        <div className="fcc-diff-container">
          <DiffView diff={diffText} defaultExpanded={true} />
        </div>
      )}
    </div>
  )
}

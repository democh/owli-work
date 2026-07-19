/**
 * DiffView - 渲染 unified diff 格式文本为带颜色的 diff 视图
 *
 * 支持：
 * - 绿色高亮新增行（+）
 * - 红色高亮删除行（-）
 * - 灰色显示上下文行
 * - @@ hunk 头部显示为淡蓝色
 * - 可折叠/展开
 */
import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'

interface DiffViewProps {
  diff: string
  /** 默认是否展开 */
  defaultExpanded?: boolean
  /** 最大显示行数（超出后截断并提示） */
  maxLines?: number
}

/** 从 diff 文本中解析每一行的类型 */
function classifyLine(line: string): 'add' | 'del' | 'hunk' | 'header' | 'ctx' {
  if (line.startsWith('+++') || line.startsWith('---')) return 'header'
  if (line.startsWith('@@')) return 'hunk'
  if (line.startsWith('+')) return 'add'
  if (line.startsWith('-')) return 'del'
  return 'ctx'
}

export function DiffView({ diff, defaultExpanded = true, maxLines = 80 }: DiffViewProps) {
  const [expanded, setExpanded] = useState(defaultExpanded)

  if (!diff || !diff.trim()) return null

  const lines = diff.split('\n')
  const truncated = lines.length > maxLines
  const displayLines = truncated ? lines.slice(0, maxLines) : lines

  return (
    <div className="diff-view">
      <div className="diff-view-header" onClick={() => setExpanded(!expanded)}>
        <span className="diff-view-toggle">
          {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        </span>
        <span className="diff-view-label">Diff</span>
        <span className="diff-view-stats">
          {lines.length} 行
        </span>
      </div>
      {expanded && (
        <div className="diff-view-body">
          <pre className="diff-view-pre">
            {displayLines.map((line, i) => {
              const cls = classifyLine(line)
              return (
                <div key={i} className={`diff-line diff-line-${cls}`}>
                  <span className="diff-line-content">{line || ' '}</span>
                </div>
              )
            })}
            {truncated && (
              <div className="diff-line diff-line-truncated">
                <span className="diff-line-content">… 省略 {lines.length - maxLines} 行</span>
              </div>
            )}
          </pre>
        </div>
      )}
    </div>
  )
}

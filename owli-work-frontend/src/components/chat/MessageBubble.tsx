import { useState, memo } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown, ChevronRight, Brain, FileText } from 'lucide-react'
import type {
  Block,
  ChatTurn,
  MarkdownBlock,
  ReasoningBlockData,
  ToolBlockData,
  SearchBlockData,
  PlanBlockData,
  FileBlockData,
  ConfirmationBlockData,
  WarningBlockData,
  ErrorBlockData,
  UsageBlockData,
  ContextCompressedBlockData,
  VerifyResultBlockData,
} from '@/lib/types'
import type { PlanStepStatus } from './PlanBlock'
import { ToolBlock } from './ToolBlock'
import { FileChangeCard } from './FileChangeCard'
import { PlanBlock } from './PlanBlock'
import { SearchCard } from './SearchCard'
import { FileCard } from './FileCard'
import { FileDeliverList } from './FileDeliverList'
import { ConfirmationCard } from './ConfirmationCard'
import { VerifyBadge } from './VerifyBadge'
import { MessageActions } from './MessageActions'
import { MetaLine } from './MetaBadges'
import { MarkdownContent } from './MarkdownContent'

interface MessageBubbleProps {
  turn: ChatTurn
  onConfirm?: (requestId: string, decision: 'approve' | 'reject') => void
  onRetry?: () => void
}

/* ── ReasoningBlock: 可折叠推理过程 ── */

function ReasoningBlock({ reasoning }: { reasoning: string }) {
  const [expanded, setExpanded] = useState(false)
  const preview = reasoning.length > 100 ? reasoning.substring(0, 100) + '…' : reasoning

  return (
    <div className={`reasoning-block${expanded ? ' expanded' : ''}`}>
      <div className="reasoning-header" onClick={() => setExpanded(!expanded)}>
        <Brain size={14} />
        <span className="reasoning-label">推理过程</span>
        <span className="reasoning-toggle">
          {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        </span>
      </div>
      {expanded ? (
        <div className="reasoning-content">{reasoning}</div>
      ) : (
        <div className="reasoning-preview">{preview}</div>
      )}
    </div>
  )
}

/* ── Block 渲染 ── */

function renderBlock(
  block: Block,
  key: string,
  opts: {
    streaming?: boolean
    onConfirm?: (requestId: string, decision: 'approve' | 'reject') => void
    confirmResolved?: boolean
  },
): ReactNode {
  switch (block.type) {
    case 'markdown':
      return <MarkdownContent key={key} text={(block as MarkdownBlock).text} streaming={opts.streaming} />
    case 'reasoning':
      return <ReasoningBlock key={key} reasoning={(block as ReasoningBlockData).text} />
    case 'tool': {
      const b = block as ToolBlockData
      // 文件操作工具：渲染专属文件卡片（可点击联动编辑器/Diff）
      if (b.name === 'read_file' || b.name === 'write_file' || b.name === 'edit_file') {
        return <FileChangeCard key={key} name={b.name} args={b.args} result={b.result ?? undefined} />
      }
      return <ToolBlock key={key} name={b.name} args={b.args} result={b.result ?? undefined} />
    }
    case 'search':
      return <SearchCard key={key} resultText={(block as SearchBlockData).resultText} />
    case 'plan': {
      const b = block as PlanBlockData
      return <PlanBlock key={key} steps={b.steps} stepStatuses={b.statuses as PlanStepStatus[]} />
    }
    case 'file': {
      const b = block as FileBlockData
      return <FileCard key={key} filename={b.filename ?? ''} path={b.path ?? ''} size={b.size ?? 0} description={b.description} />
    }
    case 'warning':
      return <MetaLine key={key} text={'⚠ ' + (block as WarningBlockData).content} cls="warn" />
    case 'context_compressed': {
      const b = block as ContextCompressedBlockData
      const before = b.before_messages ?? '?'
      const after = b.after_messages ?? b.kept ?? '?'
      const saved = b.saved_tokens ?? 0
      const mode = b.has_summary ? '摘要' : '截断'
      const detail = saved > 0
        ? `[上下文已压缩: ${before}→${after}条, 节省~${saved.toLocaleString()} tokens (${mode})]`
        : `[上下文已压缩: ${before}→${after}条消息 (${mode})]`
      return <MetaLine key={key} text={detail} cls="warn" />
    }
    case 'error':
      return <MetaLine key={key} text={'✗ ' + (block as ErrorBlockData).content} cls="error" />
    case 'verify_result': {
      const b = block as VerifyResultBlockData
      return (
        <VerifyBadge
          key={key}
          path={b.path ?? ''}
          passed={b.passed ?? true}
          tool={b.tool ?? ''}
          errors={b.errors}
          warnings={b.warnings}
          summary={b.summary ?? ''}
        />
      )
    }
    case 'usage': {
      const b = block as UsageBlockData
      return <MetaLine key={key} text={`tokens: prompt=${b.prompt_tokens} completion=${b.completion_tokens} total=${b.total_tokens}`} />
    }
    case 'confirmation': {
      const b = block as ConfirmationBlockData
      return (
        <ConfirmationCard
          key={key}
          toolName={b.tool_name ?? ''}
          args={b.args ?? {}}
          reason={b.reason ?? ''}
          requestId={b.request_id ?? ''}
          onDecision={opts.onConfirm || (() => {})}
          resolved={opts.confirmResolved}
        />
      )
    }
    default:
      return null
  }
}

/* ── Component ── */

export function MessageBubble({ turn, onConfirm, onRetry }: MessageBubbleProps) {
  const { role, blocks = [], content, streaming, files } = turn
  const isUser = role === 'user'

  // 用户消息：直接渲染文本 + 文件
  if (isUser) {
    return (
      <div className="msg user">
        <div className="msg-label">你</div>
        <div className="msg-bubble">
          {files && files.length > 0 && (
            <div className="msg-files">
              {files.map((file, i) => (
                <span key={i} className="msg-file-tag">
                  <FileText size={12} />
                  {file.filename}
                </span>
              ))}
            </div>
          )}
          {content && <MarkdownContent text={content} />}
          {content && <MessageActions content={content} role={role} />}
        </div>
      </div>
    )
  }

  // Assistant 消息：按 blocks 顺序渲染
  const lastMarkdownIdx = blocks.map((b) => b.type).lastIndexOf('markdown')
  const textContent = blocks
    .filter((b): b is MarkdownBlock => b.type === 'markdown')
    .map((b) => b.text)
    .join('\n\n')

  // 预扫描：收集所有 file block 的路径，用于去重 write_file tool block
  const filePaths = new Set(
    blocks
      .filter((b): b is FileBlockData => b.type === 'file')
      .map((b) => b.path ?? '')
      .filter(Boolean),
  )

  // 预扫描：将连续的 file blocks 聚合为 FileDeliverList
  const elements: ReactNode[] = []
  let i = 0
  while (i < blocks.length) {
    const block = blocks[i]
    // write_file tool block 有对应 file block 时跳过（避免重复渲染，交付列表由 FileDeliverList 统一展示）
    if (block.type === 'tool') {
      const tb = block as ToolBlockData
      if (tb.name === 'write_file') {
        const toolPath = typeof tb.args === 'object' && tb.args
          ? (tb.args as Record<string, unknown>).path as string ?? ''
          : ''
        if (toolPath && filePaths.has(toolPath)) {
          i++
          continue
        }
      }
    }
    if (block.type === 'file') {
      // 收集连续的 file blocks
      const fileGroup: FileBlockData[] = []
      while (i < blocks.length && blocks[i].type === 'file') {
        fileGroup.push(blocks[i] as FileBlockData)
        i++
      }
      elements.push(
        <FileDeliverList key={`files-${i}`} files={fileGroup} />
      )
      continue // i 已在 while 内推进
    }
    // 非 file block：正常渲染
    let confirmResolved = false
    if (block.type === 'confirmation') {
      const toolName = (block as ConfirmationBlockData).tool_name
      confirmResolved = blocks.slice(i + 1).some(
        (b) => b.type === 'tool' && (b as ToolBlockData).name === toolName,
      )
    }
    elements.push(renderBlock(block, `b-${i}`, {
      streaming: streaming && i === lastMarkdownIdx,
      onConfirm,
      confirmResolved,
    }))
    i++
  }

  return (
    <div className="msg agent">
      <div className="msg-label">Agent</div>
      <div className="msg-bubble">
        {elements}

        {blocks.length === 0 && (
          <div className="typing">
            <span /><span /><span />
          </div>
        )}

        {!streaming && textContent && (
          <MessageActions content={textContent} role={role} onRetry={onRetry} />
        )}
      </div>
    </div>
  )
}

// React.memo：已完成（非流式）的消息跳过重渲染
export const MemoizedMessageBubble = memo(MessageBubble, (prev, next) => {
  const pt = prev.turn
  const nt = next.turn
  if (pt.streaming || nt.streaming) return false
  return pt.id === nt.id &&
    (pt.blocks?.length ?? 0) === (nt.blocks?.length ?? 0) &&
    pt.content === nt.content &&
    prev.onConfirm === next.onConfirm &&
    prev.onRetry === next.onRetry
})

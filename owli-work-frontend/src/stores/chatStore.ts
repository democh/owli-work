/**
 * 聊天消息流 Store（Turn/Block 结构，schema_version=2）
 *
 * 设计：
 * - 状态持有 turns（渲染单元），每个 assistant turn 由有序 blocks 构成。
 * - applyEvent 为「block reducer」：与后端 turn_assembler.feed 规则完全一致，
 *   实时增量组装 blocks；turn_complete 用后端权威 blocks 替换该次交互的 turns。
 * - session_switched 直接载入权威 turns（不再事件回放）。
 * 三态（实时 / turn_complete 替换 / 刷新历史）渲染同一 block 数组，效果一致。
 */
import { create } from 'zustand'
import type {
  Block,
  ChatTurn,
  MarkdownBlock,
  PlanBlockData,
  ReasoningBlockData,
  ServerEvent,
  ToolBlockData,
} from '@/lib/types'

// ── 辅助函数 ──

let turnCounter = 0
export function nextTurnId(): string {
  return `turn-${Date.now()}-${++turnCounter}`
}

let toolCounter = 0
function nextToolId(): string {
  return `tool-${Date.now()}-${++toolCounter}`
}

/** 时间戳归一化为毫秒（后端为秒级 float）。 */
function normalizeTs(ts?: number): number {
  if (!ts) return Date.now()
  return ts < 1e12 ? ts * 1000 : ts
}

/** 规范化后端回传的 turn：归一化时间戳、清 streaming。 */
function normalizeTurn(t: ChatTurn): ChatTurn {
  return {
    ...t,
    created_at: normalizeTs(t.created_at),
    streaming: false,
  }
}

/** 确保存在可写入的当前 assistant turn，返回克隆后的 turns 数组与索引。 */
function ensureAssistant(
  turns: ChatTurn[],
  currentTurnId: string | null,
): { turns: ChatTurn[]; idx: number } {
  const arr = [...turns]
  let idx = currentTurnId ? arr.findIndex((t) => t.id === currentTurnId) : -1
  if (idx < 0 || arr[idx].role !== 'assistant') {
    const t: ChatTurn = {
      id: nextTurnId(),
      role: 'assistant',
      created_at: Date.now(),
      blocks: [],
      streaming: true,
    }
    arr.push(t)
    idx = arr.length - 1
  }
  return { turns: arr, idx }
}

/** 克隆 turns[idx] 及其 blocks，返回可安全 mutate 的 turn（并写回数组）。 */
function cloneTurn(turns: ChatTurn[], idx: number): ChatTurn {
  const t: ChatTurn = { ...turns[idx], blocks: [...(turns[idx].blocks ?? [])] }
  turns[idx] = t
  return t
}

function isSearchTool(name: string, args: Record<string, unknown> | string): boolean {
  const argsStr = typeof args === 'object' ? String((args as Record<string, unknown>).command ?? '') : String(args)
  return (name === 'run_shell' && argsStr.includes('search.py')) || name === 'web_search'
}

// 简单事件 → block：直接拷贝这些键
const SIMPLE_BLOCK_KEYS: Record<string, string[]> = {
  warning: ['content'],
  usage: ['prompt_tokens', 'completion_tokens', 'total_tokens'],
  context_compressed: [
    'before_messages', 'after_messages', 'before_tokens',
    'after_tokens', 'saved_tokens', 'has_summary', 'kept',
  ],
}

// ── Store 定义 ──

interface ChatState {
  turns: ChatTurn[]
  currentTurnId: string | null
  busy: boolean
  historyLoaded: boolean
  // actions
  handleEvent: (ev: ServerEvent) => void
  handleBatchEvents: (events: ServerEvent[]) => void
  sendUserTurn: (turn: ChatTurn) => void
  loadTurns: (turns: ChatTurn[]) => void
  reset: () => void
}

/**
 * 对纯数据状态应用单个事件，返回需要更新的字段（纯函数，不调用 set）。
 * 组装规则与后端 turn_assembler.feed 保持一致。
 */
function applyEvent(
  state: Pick<ChatState, 'turns' | 'currentTurnId' | 'busy' | 'historyLoaded'>,
  ev: ServerEvent,
): Partial<ChatState> {
  const et = ev.type

  // ── 外部来源用户消息（渠道会话被实时观看时插入用户气泡）──
  // 注意：Web 自身消息由前端本地 sendUserTurn 插入，Agent 不发 user_message，故无重复。
  if (et === 'user_message') {
    const content = (ev as { content?: string }).content ?? ''
    const turn: ChatTurn = {
      id: nextTurnId(),
      role: 'user',
      created_at: Date.now(),
      content,
    }
    return { turns: [...state.turns, turn], currentTurnId: null, busy: true }
  }

  // ── 流式正文 ──
  if (et === 'content_delta') {
    const content = (ev as { content?: string }).content ?? ''
    if (!content || content === 'None') return {}
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    turn.streaming = true
    const blocks = turn.blocks!
    const last = blocks[blocks.length - 1]
    if (last && last.type === 'markdown') {
      blocks[blocks.length - 1] = { type: 'markdown', text: (last as MarkdownBlock).text + content }
    } else {
      blocks.push({ type: 'markdown', text: content })
    }
    return { turns, currentTurnId: turn.id }
  }

  if (et === 'reasoning_delta' || et === 'reasoning') {
    const content = (ev as { content?: string }).content ?? ''
    if (!content || content === 'None') return {}
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    const blocks = turn.blocks!
    const rIdx = blocks.findIndex((b) => b.type === 'reasoning')
    if (rIdx >= 0) {
      blocks[rIdx] = { type: 'reasoning', text: (blocks[rIdx] as ReasoningBlockData).text + content }
    } else {
      blocks.unshift({ type: 'reasoning', text: content })
    }
    return { turns, currentTurnId: turn.id }
  }

  // ── 工具事件 ──
  if (et === 'tool_call') {
    const e = ev as { name: string; args: Record<string, unknown> | string; id?: string }
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    const block: ToolBlockData = {
      type: 'tool',
      id: e.id || nextToolId(),
      name: e.name,
      args: e.args,
      result: null,
      status: 'running',
    }
    turn.blocks!.push(block)
    return { turns, currentTurnId: turn.id }
  }

  if (et === 'tool_result') {
    const e = ev as { name?: string; result?: string }
    const name = e.name ?? ''
    const result = e.result ?? ''
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    const blocks = turn.blocks!
    // FIFO：匹配首个同名且仍在 running 的 tool 块
    const matchIdx = blocks.findIndex(
      (b) => b.type === 'tool' && (b as ToolBlockData).name === name && (b as ToolBlockData).status === 'running',
    )
    if (matchIdx >= 0) {
      const tb = blocks[matchIdx] as ToolBlockData
      const isError = result.startsWith('Error:')
      blocks[matchIdx] = { ...tb, result, status: isError ? 'error' : 'success' }
      if (!isError && isSearchTool(tb.name, tb.args)) {
        blocks.push({ type: 'search', resultText: result })
      }
    }
    return { turns, currentTurnId: turn.id }
  }

  // ── 规划 & 反思 ──
  if (et === 'plan_created') {
    const steps = (ev as { steps?: string[] }).steps ?? []
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    turn.blocks!.push({
      type: 'plan',
      steps,
      statuses: steps.map((_, i) => (i === 0 ? 'active' : 'pending')),
    })
    return { turns, currentTurnId: turn.id }
  }

  // ── 计划更新 ──
  if (et === 'plan_update') {
    const e = ev as { steps?: Array<{ step: string; status: string }> }
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    const blocks = turn.blocks!
    // 更新最近的 plan 块状态
    const planIdx = [...blocks].reverse().findIndex((b) => b.type === 'plan')
    if (planIdx >= 0 && e.steps) {
      const realIdx = blocks.length - 1 - planIdx
      const plan = blocks[realIdx] as PlanBlockData
      const statuses = [...plan.statuses]
      const statusMap: Record<string, string> = {
        completed: 'done', in_progress: 'active', pending: 'pending',
      }
      // 归一化模糊匹配
      const normalize = (s: string) => s.toLowerCase().replace(/\s+/g, '')
      const normExisting = plan.steps.map(normalize)
      e.steps.forEach((u, uIdx) => {
        const normDesc = normalize(u.step)
        let matched = false
        // 1. 精确 → 2. 归一化 → 3. 包含
        for (let i = 0; i < plan.steps.length && i < statuses.length; i++) {
          if (plan.steps[i] === u.step || normExisting[i] === normDesc) {
            statuses[i] = statusMap[u.status] ?? u.status
            matched = true
            break
          }
        }
        if (!matched) {
          for (let i = 0; i < normExisting.length && i < statuses.length; i++) {
            if (normDesc && (normExisting[i].includes(normDesc) || normDesc.includes(normExisting[i]))) {
              statuses[i] = statusMap[u.status] ?? u.status
              matched = true
              break
            }
          }
        }
        // 4. 兜底：按索引顺序匹配
        if (!matched && uIdx < statuses.length) {
          statuses[uIdx] = statusMap[u.status] ?? u.status
        }
      })
      blocks[realIdx] = { ...plan, statuses }
    }
    return { turns, currentTurnId: turn.id }
  }

  // ── 文件 / 确认 ──
  if (et === 'file_ready') {
    const e = ev as { filename?: string; path?: string; size?: number; description?: string }
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    turn.blocks!.push({ type: 'file', filename: e.filename, path: e.path, size: e.size, description: e.description })
    return { turns, currentTurnId: turn.id }
  }

  if (et === 'confirmation_request') {
    const e = ev as { tool_name?: string; args?: Record<string, unknown>; reason?: string; request_id?: string }
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    turn.blocks!.push({
      type: 'confirmation',
      tool_name: e.tool_name,
      args: e.args,
      reason: e.reason,
      request_id: e.request_id,
    })
    return { turns, currentTurnId: turn.id }
  }

  // ── 简单元数据块 ──
  if (et in SIMPLE_BLOCK_KEYS) {
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    const block: Record<string, unknown> = { type: et }
    for (const k of SIMPLE_BLOCK_KEYS[et]) block[k] = (ev as unknown as Record<string, unknown>)[k]
    turn.blocks!.push(block as unknown as Block)
    return { turns, currentTurnId: turn.id }
  }

  // ── AutoVerify 验证结果（Code 模式）──
  if (et === 'verify_result') {
    const e = ev as { path?: string; passed?: boolean; tool?: string; errors?: string[]; warnings?: string[]; summary?: string }
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    turn.blocks!.push({
      type: 'verify_result',
      path: e.path,
      passed: e.passed,
      tool: e.tool,
      errors: e.errors,
      warnings: e.warnings,
      summary: e.summary,
    } as unknown as Block)
    return { turns, currentTurnId: turn.id }
  }

  // ── 完成 / 错误 ──
  if (et === 'done') {
    const doneContent = (ev as { content?: string }).content
    let turns = state.turns.map((t) =>
      t.role === 'assistant' && t.streaming ? { ...t, streaming: false } : t,
    )
    if (doneContent) {
      // 无流式正文时以 done.content 兜底最后一个 assistant turn
      const lastIdx = [...turns].reverse().findIndex((t) => t.role === 'assistant')
      if (lastIdx >= 0) {
        const realIdx = turns.length - 1 - lastIdx
        const t = turns[realIdx]
        const blocks = [...(t.blocks ?? [])]
        const hasMd = blocks.some((b) => b.type === 'markdown' && (b as MarkdownBlock).text)
        if (!hasMd) {
          blocks.push({ type: 'markdown', text: doneContent })
          turns = turns.map((x, i) => (i === realIdx ? { ...x, blocks, streaming: false } : x))
        }
      }
    }
    return { turns, busy: false, currentTurnId: null }
  }

  if (et === 'error') {
    const e = ev as { content?: string }
    const { turns, idx } = ensureAssistant(state.turns, state.currentTurnId)
    const turn = cloneTurn(turns, idx)
    turn.streaming = false
    turn.blocks!.push({ type: 'error', content: e.content ?? '' })
    return { turns, busy: false, currentTurnId: null }
  }

  // ── 权威 turns 回传 / 会话切换 ──
  if (et === 'turn_complete') {
    const backend = ((ev as { turns?: ChatTurn[] }).turns ?? []).map(normalizeTurn)
    // 用后端权威 assistant turns 替换最近一条 user turn 之后的内容
    const turns = [...state.turns]
    let lastUser = -1
    for (let i = turns.length - 1; i >= 0; i--) {
      if (turns[i].role === 'user') { lastUser = i; break }
    }
    const head = turns.slice(0, lastUser + 1)
    return { turns: [...head, ...backend], currentTurnId: null }
  }

  if (et === 'session_switched') {
    const turns = ((ev as { turns?: ChatTurn[] }).turns ?? []).map(normalizeTurn)
    return { turns, currentTurnId: null, busy: false, historyLoaded: true }
  }

  if (et === 'reset_ok' || et === 'session_created') {
    return { turns: [], currentTurnId: null, busy: false }
  }

  // no-op 事件
  return {}
}

export const useChatStore = create<ChatState>((set) => ({
  turns: [],
  currentTurnId: null,
  busy: false,
  historyLoaded: false,

  handleEvent: (ev) => {
    set((state) => applyEvent(state, ev))
  },

  handleBatchEvents: (events) => {
    set((state) => {
      let s: Pick<ChatState, 'turns' | 'currentTurnId' | 'busy' | 'historyLoaded'> = state
      let i = 0
      while (i < events.length) {
        const ev = events[i]
        // 合并连续的 content_delta，减少数组拷贝
        if (ev.type === 'content_delta') {
          let delta = ev.content
          let j = i + 1
          while (j < events.length && events[j].type === 'content_delta') {
            delta += (events[j] as { content: string }).content
            j++
          }
          const patch = applyEvent(s, { ...ev, content: delta })
          s = { ...s, ...patch }
          i = j
          continue
        }
        if (ev.type === 'reasoning_delta') {
          let delta = ev.content
          let j = i + 1
          while (j < events.length && events[j].type === 'reasoning_delta') {
            delta += (events[j] as { content: string }).content
            j++
          }
          const patch = applyEvent(s, { ...ev, content: delta })
          s = { ...s, ...patch }
          i = j
          continue
        }
        const patch = applyEvent(s, ev)
        s = { ...s, ...patch }
        i++
      }
      return s
    })
  },

  sendUserTurn: (turn) => {
    set((state) => ({
      turns: [...state.turns, turn],
      currentTurnId: null,
      busy: true,
    }))
  },

  loadTurns: (turns) => {
    set({ turns: turns.map(normalizeTurn), currentTurnId: null, historyLoaded: true })
  },

  reset: () => {
    set({ turns: [], currentTurnId: null, busy: false, historyLoaded: false })
  },
}))

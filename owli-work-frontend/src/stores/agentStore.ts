/**
 * Agent 元数据 Store
 *
 * 管理 Agent 配置、技能、会话、Token、计划等低频更新数据。
 * 与 chatStore 分离，使 TopBar 等组件不受消息流高频更新影响。
 */
import { create } from 'zustand'
import type {
  ServerEvent,
  SessionSummary,
  SkillSummary,
} from '@/lib/types'

// ── 纯函数：对单个事件应用 agent 状态变更 ──

/**
 * 对纯数据状态应用单个事件，返回需要更新的字段。
 * 这是一个纯函数，不调用 set()，便于批量处理和会话回放。
 * 与 chatStore 的 applyEvent 对齐，确保实时与回放使用完全相同的逻辑。
 */
function applyAgentEvent(
  state: Pick<AgentState, 'planSteps' | 'browserActive' | 'sshActive' | 'dbActive' | 'calendarActive' | 'totalTokens' | 'tokenWarning' | 'model' | 'workspace' | 'tools' | 'skills'>,
  ev: ServerEvent,
): Partial<AgentState> {
  switch (ev.type) {
    case 'plan_created': {
      return {
        planSteps: {
          steps: ev.steps,
          statuses: ev.steps.map((_, i) => (i === 0 ? 'active' : 'pending')),
        },
      }
    }
    case 'plan_update': {
      const p = state.planSteps
      if (!p || !ev.steps) return {}
      const statuses = [...p.statuses]
      const statusMap: Record<string, string> = {
        completed: 'done', in_progress: 'active', pending: 'pending',
      }
      const normalize = (s: string) => s.toLowerCase().replace(/\s+/g, '')
      const normExisting = p.steps.map(normalize)
      ev.steps.forEach((u, uIdx) => {
        const normDesc = normalize(u.step)
        let matched = false
        for (let i = 0; i < p.steps.length && i < statuses.length; i++) {
          if (p.steps[i] === u.step || normExisting[i] === normDesc) {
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
        if (!matched && uIdx < statuses.length) {
          statuses[uIdx] = statusMap[u.status] ?? u.status
        }
      })
      return { planSteps: { ...p, statuses } }
    }
    case 'browser_started':
      return { browserActive: true }
    case 'browser_closed':
      return { browserActive: false }
    case 'ssh_tool_connected':
      return { sshActive: true }
    case 'ssh_tool_disconnected':
      return { sshActive: false }
    case 'db_connected':
    case 'db_query_result':
      return { dbActive: true }
    case 'db_disconnected':
      return { dbActive: false }
    case 'tool_call': {
      // Agent 调用 calendar_* 工具时激活日历面板
      const toolName = (ev as { name?: string }).name || ''
      if (toolName.startsWith('calendar_')) {
        return { calendarActive: true }
      }
      return {}
    }
    case 'token_warning':
      return { tokenWarning: { usage_pct: ev.usage_pct, message: ev.message } }
    case 'compress_result':
      return {
        totalTokens: ev.after_tokens ?? state.totalTokens,
        tokenWarning: ev.compressed ? null : state.tokenWarning,
      }
    case 'info': {
      return {
        model: ev.model ?? state.model,
        workspace: ev.workspace ?? state.workspace,
        tools: ev.tools ?? state.tools,
        skills: ev.skills ?? state.skills,
        totalTokens: ev.total_tokens ?? state.totalTokens,
      }
    }
    default:
      return {}
  }
}

// ── 辅助函数：会话列表去重 + 时间戳归一化 ──

function normalizeSessions(sessions: SessionSummary[]): SessionSummary[] {
  const seen = new Set<string>()
  return sessions
    .filter((s) => {
      if (seen.has(s.session_id)) return false
      seen.add(s.session_id)
      return true
    })
    .map((s) => ({
      ...s,
      // 后端返回 updated_at 为秒级时间戳，前端统一为毫秒
      updated_at: s.updated_at < 1e12 ? s.updated_at * 1000 : s.updated_at,
    }))
}

// ── Store 定义 ──

export interface PlanState {
  steps: string[]
  statuses: string[]
}

interface AgentState {
  model: string
  workspace: string
  tools: string[]
  skills: SkillSummary[]
  totalTokens: number
  tokenWarning: { usage_pct: number; message: string } | null
  memoryResult: string | null
  browserActive: boolean
  sshActive: boolean
  dbActive: boolean
  calendarActive: boolean
  planSteps: PlanState | null
  // 会话
  sessions: SessionSummary[]
  activeSessionId: string | null
  // actions
  handleEvent: (ev: ServerEvent) => void
  reset: () => void
}

export const useAgentStore = create<AgentState>((set) => ({
  model: '',
  workspace: '',
  tools: [],
  skills: [],
  totalTokens: 0,
  tokenWarning: null,
  memoryResult: null,
  browserActive: false,
  sshActive: false,
  dbActive: false,
  calendarActive: false,
  planSteps: null,
  // 会话
  sessions: [],
  activeSessionId: null,

  handleEvent: (ev) => {
    // session 管理类事件单独处理（不在事件流中，不会被回放）
    switch (ev.type) {
      case 'session_list': {
        const deduped = normalizeSessions(ev.sessions)
        set({ sessions: deduped })
        return
      }
      case 'session_created': {
        try { localStorage.setItem('lastActiveSessionId', ev.session_id) } catch {}
        set({ activeSessionId: ev.session_id })
        return
      }
      case 'session_switched': {
        try { localStorage.setItem('lastActiveSessionId', ev.session_id) } catch {}

        // 直接从权威 turns 的 blocks 派生面板状态（不再事件回放）
        // 确保刷新后/历史加载时与实时对话渲染完全一致
        set((s) => {
          let planSteps: PlanState | null = null
          for (const turn of ev.turns ?? []) {
            for (const block of turn.blocks ?? []) {
              if (block.type === 'plan') {
                planSteps = { steps: block.steps, statuses: block.statuses }
              }
            }
          }
          return {
            ...s,
            activeSessionId: ev.session_id,
            totalTokens: ev.metadata?.total_tokens ?? 0,
            planSteps,
            browserActive: false,
            sshActive: false,
            dbActive: false,
            calendarActive: false,
            tokenWarning: null,
          }
        })
        return
      }
      case 'skill_list':
        set({ skills: ev.skills })
        return
      case 'memory_list_result':
        set({ memoryResult: ev.result })
        return
      default:
        // 会话相关事件统一走 applyAgentEvent 纯函数
        set((s) => applyAgentEvent(s, ev))
    }
  },

  reset: () => {
    set({
      model: '',
      tools: [],
      skills: [],
      totalTokens: 0,
      tokenWarning: null,
      memoryResult: null,
      browserActive: false,
      sshActive: false,
      dbActive: false,
      calendarActive: false,
      planSteps: null,
      activeSessionId: null,
    })
  },
}))

import { describe, it, expect, beforeEach } from 'vitest'
import { useChatStore, nextTurnId } from '../chatStore'
import type { ServerEvent, ChatTurn, Block, MarkdownBlock, ToolBlockData } from '@/lib/types'

/* ═══ chatStore 事件处理测试（Turn/Block 结构） ═══ */

// ── 辅助函数 ──

/** 取最后一个 assistant turn。 */
function lastAssistant(turns: ChatTurn[]): ChatTurn | undefined {
  for (let i = turns.length - 1; i >= 0; i--) {
    if (turns[i].role === 'assistant') return turns[i]
  }
  return undefined
}

/** 合并 assistant turn 的所有 markdown 块文本。 */
function markdownText(turn: ChatTurn | undefined): string {
  if (!turn?.blocks) return ''
  return turn.blocks
    .filter((b): b is MarkdownBlock => b.type === 'markdown')
    .map((b) => b.text)
    .join('')
}

/** 判断 turn.blocks 是否含某类型块。 */
function hasBlock(turn: ChatTurn | undefined, type: Block['type']): boolean {
  return !!turn?.blocks?.some((b) => b.type === type)
}

function makeUserTurn(content: string): ChatTurn {
  return { id: 'user-1', role: 'user', created_at: 1000, content, files: [] }
}

describe('chatStore', () => {
  beforeEach(() => {
    useChatStore.getState().reset()
  })

  // ── 辅助函数 ──

  describe('nextTurnId', () => {
    it('should generate unique IDs with correct format', () => {
      const id1 = nextTurnId()
      const id2 = nextTurnId()
      expect(id1).not.toBe(id2)
      expect(id1).toMatch(/^turn-\d+-\d+$/)
    })
  })

  // ── content_delta 事件 ──

  describe('handleEvent - content_delta', () => {
    it('should create assistant turn with a markdown block', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Hello' })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(1)
      expect(state.turns[0].role).toBe('assistant')
      expect(markdownText(state.turns[0])).toBe('Hello')
      expect(state.turns[0].streaming).toBe(true)
      expect(state.currentTurnId).toBe(state.turns[0].id)
    })

    it('should append content to the trailing markdown block', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Hello' })
      store.handleEvent({ type: 'content_delta', content: ' World' })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(1)
      expect(markdownText(state.turns[0])).toBe('Hello World')
      // 连续 content 合并为单个 markdown 块
      const mdBlocks = state.turns[0].blocks!.filter((b) => b.type === 'markdown')
      expect(mdBlocks).toHaveLength(1)
    })

    it('should create new assistant turn after done', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'First' })
      store.handleEvent({ type: 'done' })
      store.handleEvent({ type: 'content_delta', content: 'Second' })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(2)
      expect(markdownText(state.turns[0])).toBe('First')
      expect(markdownText(state.turns[1])).toBe('Second')
    })

    it('should ignore empty or "None" content', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: '' })
      store.handleEvent({ type: 'content_delta', content: 'None' })
      expect(useChatStore.getState().turns).toHaveLength(0)
    })
  })

  // ── reasoning_delta / reasoning 事件 ──

  describe('handleEvent - reasoning_delta and reasoning', () => {
    it('should create a reasoning block from reasoning_delta', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'reasoning_delta', content: 'Thinking' })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(1)
      const rb = state.turns[0].blocks!.find((b) => b.type === 'reasoning')
      expect(rb).toBeDefined()
      expect((rb as { text: string }).text).toBe('Thinking')
    })

    it('should create a reasoning block from reasoning', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'reasoning', content: 'More thinking' })

      const rb = useChatStore.getState().turns[0].blocks!.find((b) => b.type === 'reasoning')
      expect((rb as { text: string }).text).toBe('More thinking')
    })

    it('should accumulate reasoning across multiple events', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'reasoning_delta', content: 'Step 1' })
      store.handleEvent({ type: 'reasoning', content: ' Step 2' })

      const rb = useChatStore.getState().turns[0].blocks!.find((b) => b.type === 'reasoning')
      expect((rb as { text: string }).text).toBe('Step 1 Step 2')
    })
  })

  // ── 各类 block 追加 ──

  describe('handleEvent - block append types', () => {
    it('should append a tool block on tool_call', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Using tool' })
      store.handleEvent({ type: 'tool_call', name: 'write_file', args: { path: '/test.txt' } })

      const turn = useChatStore.getState().turns[0]
      expect(hasBlock(turn, 'tool')).toBe(true)
      const tool = turn.blocks!.find((b) => b.type === 'tool') as ToolBlockData
      expect(tool.name).toBe('write_file')
      expect(tool.status).toBe('running')
    })

    it('should fill the tool block result on tool_result (FIFO)', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'tool_call', name: 'write_file', args: { path: '/a.txt' } })
      store.handleEvent({ type: 'tool_result', name: 'write_file', result: 'success' })

      const turn = useChatStore.getState().turns[0]
      const tool = turn.blocks!.find((b) => b.type === 'tool') as ToolBlockData
      expect(tool.result).toBe('success')
      expect(tool.status).toBe('success')
    })

    it('should mark tool block as error when result starts with "Error:"', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'tool_call', name: 'run_shell', args: { command: 'ls' } })
      store.handleEvent({ type: 'tool_result', name: 'run_shell', result: 'Error: failed' })

      const tool = useChatStore.getState().turns[0].blocks!.find((b) => b.type === 'tool') as ToolBlockData
      expect(tool.status).toBe('error')
    })

    it('should append a search block after a search tool completes', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'tool_call', name: 'web_search', args: { query: 'test' } })
      store.handleEvent({ type: 'tool_result', name: 'web_search', result: 'Found results' })

      const turn = useChatStore.getState().turns[0]
      expect(hasBlock(turn, 'search')).toBe(true)
    })

    it('should append a plan block on plan_created with statuses', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'plan_created', plan_id: 'p1', steps: ['Step 1', 'Step 2'] })

      const turn = useChatStore.getState().turns[0]
      const plan = turn.blocks!.find((b) => b.type === 'plan') as { steps: string[]; statuses: string[] }
      expect(plan.steps).toEqual(['Step 1', 'Step 2'])
      expect(plan.statuses).toEqual(['active', 'pending'])
    })

    it('should update plan statuses on plan_update', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'plan_created', plan_id: 'p1', steps: ['Step 1', 'Step 2'] })
      store.handleEvent({ type: 'plan_update', steps: [{ step: 'Step 1', status: 'completed' }, { step: 'Step 2', status: 'in_progress' }] })

      const turn = useChatStore.getState().turns[0]
      const plan = turn.blocks!.find((b) => b.type === 'plan') as { statuses: string[] }
      expect(plan.statuses).toEqual(['done', 'active'])
    })

    it('should append a confirmation block', () => {
      const store = useChatStore.getState()
      store.handleEvent({
        type: 'confirmation_request',
        tool_name: 'run_shell',
        args: { command: 'rm -rf /' },
        reason: 'Dangerous command',
        request_id: 'req-1',
      })

      expect(hasBlock(useChatStore.getState().turns[0], 'confirmation')).toBe(true)
    })

    it('should append a usage block', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Done' })
      store.handleEvent({
        type: 'usage',
        prompt_tokens: 100,
        completion_tokens: 50,
        total_tokens: 150,
      })

      expect(hasBlock(useChatStore.getState().turns[0], 'usage')).toBe(true)
    })

    it('should append a file block on file_ready', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'file_ready', filename: 'a.txt', path: '/a.txt', size: 10 })

      expect(hasBlock(useChatStore.getState().turns[0], 'file')).toBe(true)
    })
  })

  // ── done 事件 ──

  describe('handleEvent - done', () => {
    it('should set busy=false and clear streaming', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Response' })
      store.handleEvent({ type: 'done' })

      const state = useChatStore.getState()
      expect(state.busy).toBe(false)
      expect(state.turns[0].streaming).toBe(false)
    })

    it('should fallback to done.content when no markdown block exists', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'reasoning', content: 'thinking' })
      store.handleEvent({ type: 'done', content: 'Final answer' })

      const state = useChatStore.getState()
      expect(state.busy).toBe(false)
      expect(markdownText(lastAssistant(state.turns))).toBe('Final answer')
    })

    it('should mark all streaming assistant turns as not streaming', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Msg 1' })
      store.handleEvent({ type: 'done' })
      store.handleEvent({ type: 'content_delta', content: 'Msg 2' })
      store.handleEvent({ type: 'done' })

      expect(useChatStore.getState().turns.every((t) => !t.streaming)).toBe(true)
    })
  })

  // ── error 事件 ──

  describe('handleEvent - error', () => {
    it('should set busy=false and append an error block', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Partial' })
      store.handleEvent({ type: 'error', content: 'Something went wrong' })

      const state = useChatStore.getState()
      expect(state.busy).toBe(false)
      expect(state.currentTurnId).toBeNull()
      const turn = lastAssistant(state.turns)
      expect(turn?.streaming).toBe(false)
      expect(hasBlock(turn, 'error')).toBe(true)
    })
  })

  // ── reset_ok 事件 ──

  describe('handleEvent - reset_ok', () => {
    it('should clear all turns', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Some content' })
      store.handleEvent({ type: 'reset_ok' })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(0)
      expect(state.currentTurnId).toBeNull()
      expect(state.busy).toBe(false)
    })
  })

  // ── session 事件 ──

  describe('handleEvent - session events', () => {
    it('session_created should clear turns', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Old content' })
      store.handleEvent({
        type: 'session_created',
        session_id: 'new-session',
        title: 'New Session',
      })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(0)
      expect(state.currentTurnId).toBeNull()
    })

    it('session_switched should replace turns with history', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Old content' })

      const historyTurns: ChatTurn[] = [
        { id: 'hist-1', role: 'user', content: 'Hi', created_at: 1000 },
        {
          id: 'hist-2',
          role: 'assistant',
          created_at: 1001,
          blocks: [{ type: 'markdown', text: 'Hello' }],
        },
      ]
      store.handleEvent({
        type: 'session_switched',
        session_id: 'sess-1',
        turns: historyTurns,
        metadata: {
          total_tokens: 100,
          model: 'gpt-4',
        },
      })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(2)
      expect(state.turns[0].content).toBe('Hi')
      expect(markdownText(state.turns[1])).toBe('Hello')
      expect(state.currentTurnId).toBeNull()
      expect(state.historyLoaded).toBe(true)
    })
  })

  // ── turn_complete 事件 ──

  describe('handleEvent - turn_complete', () => {
    it('should replace live content after the last user turn with backend turns', () => {
      const store = useChatStore.getState()
      store.sendUserTurn(makeUserTurn('Question'))
      // 实时流式内容
      store.handleEvent({ type: 'content_delta', content: 'streaming...' })

      const backendTurns: ChatTurn[] = [
        {
          id: 'srv-1',
          role: 'assistant',
          created_at: 2000,
          blocks: [{ type: 'markdown', text: 'authoritative answer' }],
        },
      ]
      store.handleEvent({ type: 'turn_complete', session_id: 'srv-1', turns: backendTurns })

      const state = useChatStore.getState()
      // user turn 保留 + 后端权威 assistant turn 替换实时内容
      expect(state.turns).toHaveLength(2)
      expect(state.turns[0].role).toBe('user')
      expect(markdownText(state.turns[1])).toBe('authoritative answer')
      expect(state.turns[1].streaming).toBe(false)
      expect(state.currentTurnId).toBeNull()
    })
  })

  // ── no-op 事件 ──

  describe('handleEvent - no-op events', () => {
    const noopEvents: ServerEvent[] = [
      { type: 'separator' },
      { type: 'stream_end' },
      { type: 'info' },
      { type: 'skill_list', skills: [] },
      {
        type: 'token_warning',
        total_tokens: 100,
        threshold: 200,
        usage_pct: 50,
        message: 'ok',
      },
      { type: 'compress_result', compressed: false },
      { type: 'session_list', sessions: [] },
      { type: 'browser_started', session_id: 'b1' },
      { type: 'browser_closed' },
      { type: 'skill_updated', result: 'ok' },
    ]

    for (const ev of noopEvents) {
      it(`should not add turns for ${ev.type}`, () => {
        const store = useChatStore.getState()
        store.handleEvent(ev)
        expect(useChatStore.getState().turns).toHaveLength(0)
      })
    }

    it('should not change busy state for no-op events', () => {
      const store = useChatStore.getState()
      const busyBefore = useChatStore.getState().busy
      store.handleEvent({ type: 'separator' })
      expect(useChatStore.getState().busy).toBe(busyBefore)
    })
  })

  // ── handleBatchEvents ──

  describe('handleBatchEvents', () => {
    it('should process multiple events in order', () => {
      const store = useChatStore.getState()
      const events: ServerEvent[] = [
        { type: 'content_delta', content: 'Hello' },
        { type: 'content_delta', content: ' World' },
        { type: 'tool_call', name: 'search', args: {} },
        { type: 'done' },
      ]
      store.handleBatchEvents(events)

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(1)
      expect(markdownText(state.turns[0])).toBe('Hello World')
      expect(hasBlock(state.turns[0], 'tool')).toBe(true)
      expect(state.busy).toBe(false)
    })

    it('should handle empty batch', () => {
      const store = useChatStore.getState()
      store.handleBatchEvents([])
      expect(useChatStore.getState().turns).toHaveLength(0)
    })

    it('should maintain state across batch events', () => {
      const store = useChatStore.getState()
      const events: ServerEvent[] = [
        { type: 'reasoning_delta', content: 'Thinking' },
        { type: 'content_delta', content: 'Answer' },
        { type: 'tool_call', name: 'calc', args: {} },
        { type: 'tool_result', name: 'calc', result: '42' },
        { type: 'usage', prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 },
        { type: 'done' },
      ]
      store.handleBatchEvents(events)

      const turn = useChatStore.getState().turns[0]
      expect(markdownText(turn)).toBe('Answer')
      const rb = turn.blocks!.find((b) => b.type === 'reasoning')
      expect((rb as { text: string }).text).toBe('Thinking')
      expect(hasBlock(turn, 'usage')).toBe(true)
      expect(turn.streaming).toBe(false)
    })
  })

  // ── sendUserTurn ──

  describe('sendUserTurn', () => {
    it('should add user turn and set busy=true', () => {
      const store = useChatStore.getState()
      store.sendUserTurn(makeUserTurn('Test question'))

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(1)
      expect(state.turns[0].role).toBe('user')
      expect(state.turns[0].content).toBe('Test question')
      expect(state.busy).toBe(true)
      expect(state.currentTurnId).toBeNull()
    })

    it('should clear currentTurnId when sending new user turn', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Partial' })
      expect(useChatStore.getState().currentTurnId).not.toBeNull()

      store.sendUserTurn(makeUserTurn('New question'))
      expect(useChatStore.getState().currentTurnId).toBeNull()
    })
  })

  // ── loadTurns ──

  describe('loadTurns', () => {
    it('should load history turns and set historyLoaded', () => {
      const store = useChatStore.getState()
      const history: ChatTurn[] = [
        { id: 'h1', role: 'user', content: 'Hi', created_at: 1000 },
        { id: 'h2', role: 'assistant', created_at: 1001, blocks: [{ type: 'markdown', text: 'Hello' }] },
      ]
      store.loadTurns(history)

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(2)
      expect(state.historyLoaded).toBe(true)
    })

    it('should replace existing turns', () => {
      const store = useChatStore.getState()
      store.sendUserTurn(makeUserTurn('Existing'))

      const history: ChatTurn[] = [
        { id: 'h1', role: 'user', content: 'History', created_at: 500 },
      ]
      store.loadTurns(history)

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(1)
      expect(state.turns[0].content).toBe('History')
    })
  })

  // ── reset ──

  describe('reset', () => {
    it('should clear all state', () => {
      const store = useChatStore.getState()
      store.handleEvent({ type: 'content_delta', content: 'Some content' })
      store.sendUserTurn(makeUserTurn('Q'))
      store.loadTurns([{ id: 'h1', role: 'user', content: 'Hi', created_at: 1 }])

      store.reset()

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(0)
      expect(state.currentTurnId).toBeNull()
      expect(state.busy).toBe(false)
      expect(state.historyLoaded).toBe(false)
    })
  })

  // ── 完整聊天流程 ──

  describe('full chat flow', () => {
    it('should handle a complete user → assistant → done flow', () => {
      const store = useChatStore.getState()

      store.sendUserTurn(makeUserTurn('Write hello world'))
      expect(useChatStore.getState().busy).toBe(true)

      store.handleEvent({ type: 'content_delta', content: 'Here is' })
      store.handleEvent({ type: 'content_delta', content: ' hello world' })
      store.handleEvent({ type: 'done' })

      const state = useChatStore.getState()
      expect(state.turns).toHaveLength(2)
      expect(state.busy).toBe(false)
      expect(state.turns[0].role).toBe('user')
      expect(state.turns[1].role).toBe('assistant')
      expect(markdownText(state.turns[1])).toBe('Here is hello world')
      expect(state.turns[1].streaming).toBe(false)
    })

    it('should handle error during streaming', () => {
      const store = useChatStore.getState()

      store.sendUserTurn(makeUserTurn('Question'))
      store.handleEvent({ type: 'content_delta', content: 'Partial answer' })
      store.handleEvent({ type: 'error', content: 'LLM timeout' })

      const state = useChatStore.getState()
      expect(state.busy).toBe(false)
      const turn = lastAssistant(state.turns)
      expect(markdownText(turn)).toBe('Partial answer')
      expect(turn?.streaming).toBe(false)
      expect(hasBlock(turn, 'error')).toBe(true)
    })
  })
})

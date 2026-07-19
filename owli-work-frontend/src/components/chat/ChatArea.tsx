import { useEffect, useRef, useState, useCallback } from 'react'
import { ArrowDown, Bot } from 'lucide-react'
import type { ChatTurn } from '@/lib/types'
import { MemoizedMessageBubble as MessageBubble } from './MessageBubble'
import { useChatStore } from '@/stores/chatStore'
import { confirmAction, retryMessage } from '@/stores/wsConnection'

/** 检查是否需要插入分隔线（时间间隔 > 10 分钟） */
function shouldInsertSeparator(prev: ChatTurn, curr: ChatTurn): boolean {
  if (curr.created_at - prev.created_at > 10 * 60 * 1000) return true
  return false
}



export function ChatArea() {
  const turns = useChatStore((s) => s.turns)
  const busy = useChatStore((s) => s.busy)
  
  const areaRef = useRef<HTMLDivElement>(null)
  const [hasScrolledUp, setHasScrolledUp] = useState(false)

  const scrollToBottom = useCallback(() => {
    const el = areaRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
      setHasScrolledUp(false)
    }
  }, [])

  // Track scroll position
  useEffect(() => {
    const el = areaRef.current
    if (!el) return
    const onScroll = () => {
      const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 50
      setHasScrolledUp(!atBottom)
    }
    el.addEventListener('scroll', onScroll)
    return () => el.removeEventListener('scroll', onScroll)
  }, [])

  // Auto-scroll on new content
  useEffect(() => {
    if (!hasScrolledUp) scrollToBottom()
  }, [turns, hasScrolledUp, scrollToBottom])

  const showScrollBtn = hasScrolledUp && (areaRef.current?.scrollHeight ?? 0) > (areaRef.current?.clientHeight ?? 0) + 100

  return (
    <>
      <div className="messages-area" ref={areaRef}>
        {turns.length === 0 && (
          <div className="empty-state">
            <div className="empty-icon"><Bot size={28} /></div>
            <div className="empty-title">Owli Work</div>
            <div className="empty-desc">输入问题开始对话，或点击左侧菜单管理技能与记忆</div>
          </div>
        )}
        {turns.map((turn, i) => {
          const prev = i > 0 ? turns[i - 1] : null
          const showSeparator = prev && shouldInsertSeparator(prev, turn)
          return (
            <div key={turn.id}>
              {showSeparator && (
                <div className="msg-time-divider">
                  <span>{new Date(turn.created_at).toLocaleString('zh-CN', { hour: '2-digit', minute: '2-digit', month: 'short', day: 'numeric' })}</span>
                </div>
              )}
              <MessageBubble
                turn={turn}
                onConfirm={confirmAction}
                onRetry={turn.role === 'assistant' ? () => retryMessage(turn.id) : undefined}
              />
            </div>
          )
        })}
      </div>

      {/* Loading indicator */}
      <div className={`loading-indicator${busy ? ' visible' : ''}`}>
        <div className="loading-spinner" />
        <span>Agent 正在处理...</span>
      </div>

      {/* Scroll-to-bottom button */}
      <div className={`scroll-btn${showScrollBtn ? ' visible' : ''}`} onClick={scrollToBottom}>
        <ArrowDown size={16} />
      </div>
    </>
  )
}

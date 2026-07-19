/**
 * 状态栏组件
 *
 * 显示在聊天界面底部，展示：
 * - Agent 状态（idle/thinking）
 * - 连接状态
 * - Token 使用量
 * 代码相关信息（Git/符号/语言）已移至 CodePanel 状态栏。
 */
import { Circle, Zap } from 'lucide-react'
import { useChatStore } from '@/stores/chatStore'
import { useConnectionStore } from '@/stores/wsConnection'

export function StatusBar() {
  const busy = useChatStore((s) => s.busy)
  const status = useConnectionStore((s) => s.status)

  const agentStatus = busy ? 'thinking' : 'idle'
  const agentColor = busy ? '#e2a03f' : '#28c76f'

  return (
    <div className="status-bar">
      {/* Agent 状态 */}
      <div className="status-bar-section">
        <Circle size={8} fill={agentColor} color={agentColor} />
        <span className="status-bar-text">{agentStatus}</span>
      </div>

      {/* 连接状态 */}
      <div className="status-bar-section">
        <span className={`status-bar-dot ${status}`} />
        <span className="status-bar-text">{status}</span>
      </div>

      {/* 右侧占位 */}
      <div className="status-bar-spacer" />

      {/* Token 使用 */}
      <div className="status-bar-section">
        <Zap size={11} />
        <span className="status-bar-text muted">Token: --</span>
      </div>
    </div>
  )
}

import { Menu, Coins, Archive, Settings } from 'lucide-react'
import { useAgentStore } from '@/stores/agentStore'
import { useChatStore } from '@/stores/chatStore'
import { useConnectionStore, compressContext } from '@/stores/wsConnection'
import { useUIStore } from '@/stores/uiStore'

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`
  return String(n)
}

export function TopBar() {
  const status = useConnectionStore((s) => s.status)
  const busy = useChatStore((s) => s.busy)
  const totalTokens = useAgentStore((s) => s.totalTokens)
  const tokenWarning = useAgentStore((s) => s.tokenWarning)
  const toggleSidebar = useUIStore((s) => s.toggleSidebar)
  const toggleSettings = useUIStore((s) => s.toggleSettings)

  const statusClass = busy ? 'busy' : status === 'connected' ? 'connected' : status === 'reconnecting' ? 'reconnecting' : status === 'error' ? 'error' : ''
  const statusLabel = busy ? '思考中' : status === 'connected' ? '已连接' : status === 'connecting' ? '连接中' : status === 'reconnecting' ? '正在重连...' : status === 'disconnected' ? '已断开' : '错误'

  return (
    <div className="topbar">
      <button className="btn btn-ghost btn-icon" onClick={toggleSidebar} title="侧边栏">
        <Menu size={16} />
      </button>
      <span className="logo">Owli Work</span>
      {totalTokens > 0 && (
        <span className={`badge-pill token-badge${tokenWarning ? ' token-warning' : ''}`} title={`累计 token 用量: ${totalTokens}`}>
          <Coins size={12} />
          {formatTokens(totalTokens)}
        </span>
      )}
      {tokenWarning && (
        <button
          className="btn btn-sm btn-compress"
          title={tokenWarning.message}
          disabled={busy}
          onClick={compressContext}
        >
          <Archive size={12} />
          <span>压缩</span>
        </button>
      )}
      <div className="spacer" />

      <span className={`status-dot ${statusClass}`} />
      <span className="status-text">{statusLabel}</span>
      <button className="btn btn-ghost btn-icon btn-settings" onClick={toggleSettings} title="设置">
        <Settings size={15} />
      </button>
    </div>
  )
}

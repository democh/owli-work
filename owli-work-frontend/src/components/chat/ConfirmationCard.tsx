import { useState } from 'react'
import { ShieldAlert, Check, X, Clock } from 'lucide-react'

interface ConfirmationCardProps {
  toolName: string
  args: Record<string, unknown>
  reason: string
  requestId: string
  onDecision: (requestId: string, decision: 'approve' | 'reject') => void
  /** Bug-4 fix: 外部传入的已解决状态（超时/自动处理） */
  resolved?: boolean
}

export function ConfirmationCard({ toolName, args, reason, requestId, onDecision, resolved }: ConfirmationCardProps) {
  const [decided, setDecided] = useState<'approve' | 'reject' | null>(null)

  const handleDecision = (decision: 'approve' | 'reject') => {
    if (decided || resolved) return // 防止重复点击
    setDecided(decision)
    onDecision(requestId, decision)
  }

  const argsStr = JSON.stringify(args, null, 2)
  const argsShort = argsStr.length > 200 ? argsStr.substring(0, 200) + '…' : argsStr

  const isResolved = decided || resolved

  return (
    <div className={`confirmation-card${isResolved ? ' decided' : ''}`}>
      <div className="confirmation-header">
        <ShieldAlert size={15} />
        <span className="confirmation-title">
          {decided === 'approve' ? '已确认执行' : decided === 'reject' ? '已拒绝' : resolved ? '已自动处理' : '需要确认'}
        </span>
        <span className="confirmation-tool">{toolName}</span>
      </div>
      <div className="confirmation-body">
        <div className="confirmation-reason">{reason}</div>
        {argsShort !== '{}' && (
          <div className="confirmation-args">
            <code>{argsShort}</code>
          </div>
        )}
      </div>
      {!isResolved && (
        <div className="confirmation-actions">
          <button className="btn btn-sm btn-confirm" onClick={() => handleDecision('approve')}>
            <Check size={13} />
            <span>确认执行</span>
          </button>
          <button className="btn btn-sm btn-reject" onClick={() => handleDecision('reject')}>
            <X size={13} />
            <span>拒绝</span>
          </button>
        </div>
      )}
      {resolved && !decided && (
        <div className="confirmation-resolved-hint">
          <Clock size={12} />
          <span>确认超时或已被自动处理</span>
        </div>
      )}
    </div>
  )
}

/**
 * VerifyBadge - 显示 AutoVerifier 验证结果的徽章组件
 *
 * 展示在 FileChangeCard 附近：
 * - 通过：绿色 ✓ + 工具名
 * - 失败：红色 ✗ + 错误数 + 可展开错误详情
 * - 警告：黄色 ⚠ + 警告内容
 */
import { useState } from 'react'
import { Check, X, AlertTriangle, ChevronDown, ChevronRight } from 'lucide-react'

export interface VerifyBadgeProps {
  path: string
  passed: boolean
  tool: string
  errors?: string[]
  warnings?: string[]
  summary: string
}

export function VerifyBadge({ passed, tool, errors, warnings, summary }: VerifyBadgeProps) {
  const [expanded, setExpanded] = useState(false)
  const hasDetails = (errors && errors.length > 0) || (warnings && warnings.length > 0)

  return (
    <div className={`verify-badge${passed ? ' passed' : ' failed'}${hasDetails ? ' has-details' : ''}`}>
      <div
        className="verify-badge-header"
        onClick={() => hasDetails && setExpanded(!expanded)}
      >
        <span className="verify-badge-icon">
          {!passed ? (
            <X size={12} />
          ) : warnings && warnings.length > 0 ? (
            <AlertTriangle size={12} />
          ) : (
            <Check size={12} />
          )}
        </span>
        <span className="verify-badge-summary">{summary || tool}</span>
        {hasDetails && (
          <span className="verify-badge-toggle">
            {expanded ? <ChevronDown size={10} /> : <ChevronRight size={10} />}
          </span>
        )}
      </div>
      {expanded && hasDetails && (
        <div className="verify-badge-details">
          {errors && errors.map((err, i) => (
            <div key={i} className="verify-badge-error">{err}</div>
          ))}
          {warnings && warnings.map((warn, i) => (
            <div key={i} className="verify-badge-warning">{warn}</div>
          ))}
        </div>
      )}
    </div>
  )
}
